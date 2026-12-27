import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import models
from backend.api import family as family_api
from backend.db import Base, get_db
from backend.main import app
from backend.config import FAMILY_TIMEZONE


@pytest.fixture
def database():
    engine = create_engine("sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    with sessions() as db:
        family_a = models.FamilyCircle(name="A")
        family_b = models.FamilyCircle(name="B")
        db.add_all([family_a, family_b])
        db.flush()
        member_a = models.Member(family_id=family_a.id, display_name="Asha", role=models.MemberRole.ADMIN)
        member_b = models.Member(family_id=family_b.id, display_name="Ravi", role=models.MemberRole.ADMIN)
        db.add_all([member_a, member_b])
        db.commit()
        ids = (member_a.id, member_b.id, family_a.id, family_b.id)

    def override_db():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    family_api.DEMO_IDENTITY_ENABLED = True
    try:
        yield sessions, ids
    finally:
        family_api.DEMO_IDENTITY_ENABLED = False
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_models_include_required_tables_and_foreign_keys():
    assert set(Base.metadata.tables) == {
        "family_circles", "members", "family_updates", "family_events", "availability_slots",
        "call_proposals", "pending_agent_actions", "reminders", "notifications",
        "notification_preferences", "proactive_suggestions", "language_verifications",
        "users", "family_invitations", "demo_sessions",
        "member_scheduling_preferences", "busy_intervals",
        "family_commitments", "daily_scheduler_budgets", "member_daily_suggestion_budgets", "public_ai_daily_budgets",
    }
    assert models.FamilyUpdate.__table__.c.author_id.foreign_keys
    assert models.AvailabilitySlot.__table__.c.member_id.foreign_keys


def test_family_isolation_uses_demo_identity_not_client_family_id(database):
    _, (member_a, member_b, family_a, family_b) = database
    client = TestClient(app)
    response = client.get("/api/v1/family/members", headers={"X-Demo-Member-ID": str(member_a)})
    assert response.status_code == 200
    assert [item["display_name"] for item in response.json()] == ["Asha"]
    # There is no client-selected family parameter; each identity is scoped from its database member.
    other = client.get("/api/v1/family/members", headers={"X-Demo-Member-ID": str(member_b)})
    assert [item["display_name"] for item in other.json()] == ["Ravi"]
    assert family_a != family_b


def test_adding_member_initializes_default_schedule(database):
    sessions, (member_a, _, family_a, _) = database
    client = TestClient(app)
    response = client.post("/api/v1/family/members", headers={"X-Demo-Member-ID": str(member_a)}, json={"display_name": "Mira", "timezone": "Invalid/Timezone"})
    assert response.status_code == 201
    with sessions() as db:
        created = db.get(models.Member, uuid.UUID(response.json()["id"]))
        preference = db.get(models.MemberSchedulingPreference, created.id)
        assert created.family_id == family_a
        assert preference.mode == models.SchedulingMode.BUSY_TIME
        assert preference.timezone == FAMILY_TIMEZONE
        assert preference.preferred_call_start.isoformat().startswith("08:00")
        assert preference.preferred_call_end.isoformat().startswith("22:00")
        assert preference.availability_enabled and preference.confirmed_at is not None


def test_confirmed_update_is_persisted_for_own_family(database):
    sessions, (member_a, member_b, _, _) = database
    client = TestClient(app)
    response = client.post("/api/v1/family/updates/confirm", headers={"X-Demo-Member-ID": str(member_a)}, json={"content": "I finished my book."})
    assert response.status_code == 201
    assert response.json()["status"] == "approved"
    with sessions() as db:
        saved = db.scalar(select(models.FamilyUpdate).where(models.FamilyUpdate.id == uuid.UUID(response.json()["id"])))
        assert saved.author_id == member_a
        assert db.scalar(select(models.FamilyUpdate).where(models.FamilyUpdate.author_id == member_b)) is None


def test_availability_requires_timezone_and_valid_order(database):
    client = TestClient(app)
    member_id = database[1][0]
    headers = {"X-Demo-Member-ID": str(member_id)}
    invalid = client.post("/api/v1/family/availability/confirm", headers=headers, json={"starts_at": "2026-12-28T18:00:00", "ends_at": "2026-12-28T17:00:00"})
    assert invalid.status_code == 422
    start = datetime.now(timezone.utc) + timedelta(days=1)
    valid = client.post("/api/v1/family/availability/confirm", headers=headers, json={"starts_at": start.isoformat(), "ends_at": (start + timedelta(hours=1)).isoformat()})
    assert valid.status_code == 201
    assert valid.json()["confirmed"] is True


def test_demo_identity_disabled_by_default(monkeypatch, database):
    monkeypatch.setattr(family_api, "DEMO_IDENTITY_ENABLED", False)
    response = TestClient(app).get("/api/v1/family/members", headers={"X-Demo-Member-ID": str(database[1][0])})
    assert response.status_code == 401
