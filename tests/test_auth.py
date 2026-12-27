import hashlib
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import models
from backend.api import auth as auth_api, family as family_api, identity
from backend.db import Base, get_db
from backend.main import app, rate_limiter
from backend.availability import AvailabilityCalculator
from backend.agent.tools import intersect_intervals


@pytest.fixture
def auth_db(monkeypatch):
    engine = create_engine("sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)

    def override_db():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    monkeypatch.setattr("backend.security.AUTH_JWT_SECRET", "test-only-secret-with-at-least-32-bytes")
    monkeypatch.setattr(auth_api, "DEMO_SESSIONS_ENABLED", True)
    monkeypatch.setattr(identity, "DEMO_SESSIONS_ENABLED", True)
    rate_limiter._entries.clear()
    try:
        yield sessions
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def register(client, email):
    response = client.post("/api/v1/auth/register", json={"email": email, "password": "correct horse battery"})
    assert response.status_code == 201, response.text
    return response.json()["access_token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_registration_hashes_password_and_login_returns_expiring_token(auth_db):
    client = TestClient(app)
    token = register(client, "asha@example.test")
    with auth_db() as db:
        user = db.scalar(select(models.User).where(models.User.email == "asha@example.test"))
        assert user.password_hash != "correct horse battery"
        assert user.password_hash.startswith("scrypt$")
    login = client.post("/api/v1/auth/login", json={"email": "ASHA@example.test", "password": "correct horse battery"})
    assert login.status_code == 200
    assert login.json()["expires_at"]
    assert client.get("/api/v1/auth/me", headers=auth(token)).json()["email"] == "asha@example.test"


def test_public_registration_can_be_disabled_for_judge_only_production(monkeypatch, auth_db):
    from backend.api import auth as auth_api
    monkeypatch.setattr(auth_api, "PUBLIC_REGISTRATION_ENABLED", False)
    response = TestClient(app).post("/api/v1/auth/register", json={"email": "closed@example.test", "password": "ValidPassword123!"})
    assert response.status_code == 404
    with auth_db() as db:
        assert db.scalar(select(models.User).where(models.User.email == "closed@example.test")) is None


def test_expired_jwt_is_rejected(auth_db, monkeypatch):
    from backend.security import create_access_token
    from backend.models import User
    client = TestClient(app)
    register(client, "expired@example.test")
    with auth_db() as db:
        user = db.scalar(select(User).where(User.email == "expired@example.test"))
        token, _ = create_access_token(user.id, now=100, ttl_minutes=1)
    response = client.get("/api/v1/auth/me", headers=auth(token))
    assert response.status_code == 401


def test_family_creation_and_cross_family_isolation(auth_db):
    client = TestClient(app)
    first = register(client, "first@example.test")
    second = register(client, "second@example.test")
    family = client.post("/api/v1/auth/families", headers=auth(first), json={"family_name": "First", "display_name": "Asha"})
    assert family.status_code == 201
    client.post("/api/v1/auth/families", headers=auth(second), json={"family_name": "Second", "display_name": "Ravi"})
    assert client.get("/api/v1/family/members", headers=auth(first)).json()[0]["display_name"] == "Asha"
    assert client.get("/api/v1/family/members", headers=auth(second)).json()[0]["display_name"] == "Ravi"
    assert client.get("/api/v1/family/members").status_code == 401


def test_family_creation_and_invitation_join_initialize_default_scheduling(auth_db):
    client = TestClient(app)
    admin = register(client, "schedule-admin@example.test")
    invitee = register(client, "schedule-invitee@example.test")
    family = client.post("/api/v1/auth/families", headers=auth(admin), json={"family_name": "Default windows", "display_name": "Asha", "timezone": "Europe/London"})
    assert family.status_code == 201
    code = client.post("/api/v1/auth/invitations", headers=auth(admin), json={}).json()["code"]
    joined = client.post("/api/v1/auth/invitations/redeem", headers=auth(invitee), json={"code": code, "display_name": "Ravi", "timezone": "Asia/Kolkata"})
    assert joined.status_code == 201
    with auth_db() as db:
        members = db.scalars(select(models.Member).where(models.Member.family_id == uuid.UUID(family.json()["family"]["id"]))).all()
        preferences = [db.get(models.MemberSchedulingPreference, member.id) for member in members]
        assert len(preferences) == 2
        assert all(item.mode == models.SchedulingMode.BUSY_TIME and item.availability_enabled for item in preferences)
        assert {item.timezone for item in preferences} == {"Europe/London", "Asia/Kolkata"}
        assert all(item.preferred_call_start.isoformat().startswith("08:00") and item.preferred_call_end.isoformat().startswith("22:00") for item in preferences)
        assert AvailabilityCalculator(db).free_intervals(members[0].family_id, members[0].id)


def test_invitation_code_is_one_use_and_attaches_member_to_only_inviting_family(auth_db):
    client = TestClient(app)
    admin = register(client, "admin@example.test")
    invitee = register(client, "invitee@example.test")
    other = register(client, "other@example.test")
    created = client.post("/api/v1/auth/families", headers=auth(admin), json={"family_name": "Invited family", "display_name": "Asha"})
    invitation = client.post("/api/v1/auth/invitations", headers=auth(admin), json={"max_uses": 1})
    assert invitation.status_code == 201
    code = invitation.json()["code"]
    redeemed = client.post("/api/v1/auth/invitations/redeem", headers=auth(invitee), json={"code": code, "display_name": "Ravi"})
    assert redeemed.status_code == 201
    assert redeemed.json()["family_id"] == created.json()["family"]["id"]
    assert client.post("/api/v1/auth/invitations/redeem", headers=auth(other), json={"code": code, "display_name": "Meera"}).status_code == 404
    with auth_db() as db:
        row = db.scalar(select(models.FamilyInvitation))
        assert row.code_hash == hashlib.sha256(code.encode()).hexdigest()
        assert row.code_hash != code and row.uses == 1


def test_expired_invitation_is_rejected(auth_db):
    client = TestClient(app)
    admin = register(client, "invite-admin@example.test")
    invitee = register(client, "invite-new@example.test")
    client.post("/api/v1/auth/families", headers=auth(admin), json={"family_name": "Expiring invite", "display_name": "Asha"})
    code = client.post("/api/v1/auth/invitations", headers=auth(admin), json={"expires_in_hours": 1}).json()["code"]
    with auth_db() as db:
        invitation = db.scalar(select(models.FamilyInvitation))
        invitation.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
    response = client.post("/api/v1/auth/invitations/redeem", headers=auth(invitee), json={"code": code, "display_name": "Ravi"})
    assert response.status_code == 404


def test_demo_sessions_are_isolated_and_persona_switch_is_session_scoped(auth_db):
    client = TestClient(app)
    first = client.post("/api/v1/demo/sessions", json={"timezone": "America/New_York"})
    second = client.post("/api/v1/demo/sessions")
    assert first.status_code == second.status_code == 201
    first_data, second_data = first.json(), second.json()
    assert first_data["family_id"] != second_data["family_id"]
    with auth_db() as db:
        demo_members = db.scalars(select(models.Member).where(models.Member.family_id == uuid.UUID(first_data["family_id"]))).all()
        demo_preferences = [db.get(models.MemberSchedulingPreference, member.id) for member in demo_members]
        assert len(demo_preferences) == 3
        assert all(pref.mode == models.SchedulingMode.BUSY_TIME and pref.timezone == "America/New_York" and pref.availability_enabled for pref in demo_preferences)
        calculator = AvailabilityCalculator(db)
        first_free = calculator.free_intervals(demo_members[0].family_id, demo_members[0].id)
        second_free = calculator.free_intervals(demo_members[0].family_id, demo_members[1].id)
        assert intersect_intervals(first_free, second_free, now=datetime.now(timezone.utc))
        assert not db.scalars(select(models.AvailabilitySlot).where(models.AvailabilitySlot.family_id == uuid.UUID(first_data["family_id"]))).all()
    assert client.post("/api/v1/auth/invitations", headers=auth(first_data["access_token"]), json={}).status_code == 403
    target = next(item for item in first_data["members"] if item["display_name"] == "Ravi")
    switch = client.post("/api/v1/demo/sessions/switch", headers=auth(first_data["access_token"]), json={"member_id": target["id"]})
    assert switch.status_code == 200
    assert switch.json()["current_member_id"] == target["id"]
    assert client.get("/api/v1/family/me", headers=auth(first_data["access_token"])).json()["id"] == first_data["family_id"]
    foreign = client.post("/api/v1/demo/sessions/switch", headers=auth(second_data["access_token"]), json={"member_id": target["id"]})
    assert foreign.status_code == 404
    assert client.get("/api/v1/family/me", headers=auth(second_data["access_token"])).json()["id"] == second_data["family_id"]


def test_expired_demo_session_rejected_and_cleanup_removes_synthetic_family(auth_db):
    client = TestClient(app)
    data = client.post("/api/v1/demo/sessions").json()
    with auth_db() as db:
        row = db.scalar(select(models.DemoSession).where(models.DemoSession.token_hash == hashlib.sha256(data["access_token"].encode()).hexdigest()))
        row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
    assert client.get("/api/v1/family/me", headers=auth(data["access_token"])).status_code == 401
    with auth_db() as db:
        assert auth_api.cleanup_expired_demo_sessions(db) == 1
        assert db.get(models.FamilyCircle, uuid.UUID(data["family_id"])) is None


def test_raw_demo_member_header_is_denied_outside_development(auth_db, monkeypatch):
    family = models.FamilyCircle(name="Protected")
    with auth_db() as db:
        db.add(family)
        db.flush()
        member = models.Member(family_id=family.id, display_name="Asha")
        db.add(member)
        db.commit()
        member_id = member.id
    monkeypatch.setattr(family_api, "DEMO_IDENTITY_ENABLED", True)
    monkeypatch.setattr(family_api, "APP_ENV", "production")
    response = TestClient(app).get("/api/v1/family/members", headers={"X-Demo-Member-ID": str(member_id)})
    assert response.status_code == 401


def test_demo_session_creation_is_disabled_by_default(auth_db, monkeypatch):
    monkeypatch.setattr(auth_api, "DEMO_SESSIONS_ENABLED", False)
    response = TestClient(app).post("/api/v1/demo/sessions")
    assert response.status_code == 404


def test_cors_rejects_unconfigured_origin():
    response = TestClient(app).options("/api/v1/family/me", headers={
        "Origin": "https://attacker.invalid",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization",
    })
    assert "access-control-allow-origin" not in response.headers


def test_paid_intent_endpoint_is_rate_limited(auth_db):
    from backend.api.dependencies import get_intent_service

    class FakeIntent:
        def extract(self, _message):
            from backend.schemas.intent import IntentResult
            return IntentResult(intents=["unknown"])

    client = TestClient(app)
    token = register(client, "limited@example.test")
    assert client.post("/api/v1/auth/families", headers=auth(token), json={"family_name": "Limit", "display_name": "Asha"}).status_code == 201
    app.dependency_overrides[get_intent_service] = FakeIntent
    rate_limiter._entries.clear()
    try:
        responses = [client.post("/api/v1/intent", headers=auth(token), json={"message": "hello"}) for _ in range(21)]
        assert all(response.status_code == 200 for response in responses[:20])
        assert responses[-1].status_code == 429
    finally:
        app.dependency_overrides.pop(get_intent_service, None)
