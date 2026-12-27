from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import models
from backend.api import family as family_api
from backend.db import Base, get_db
from backend.main import app
from backend.scheduling_preferences import initialize_member_schedule


@pytest.fixture
def schedule_client(monkeypatch):
    engine = create_engine("sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    with sessions() as db:
        family = models.FamilyCircle(name="Schedule family")
        other = models.FamilyCircle(name="Other schedule family")
        db.add_all([family, other]); db.flush()
        actor = models.Member(family_id=family.id, display_name="Asha")
        outsider = models.Member(family_id=other.id, display_name="Ravi")
        db.add_all([actor, outsider]); db.flush()
        initialize_member_schedule(db, actor, "Asia/Kolkata")
        initialize_member_schedule(db, outsider, "Asia/Kolkata")
        db.commit()
        ids = actor.id, outsider.id

    def override():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = override
    monkeypatch.setattr(family_api, "DEMO_IDENTITY_ENABLED", True)
    try:
        yield TestClient(app), ids
    finally:
        app.dependency_overrides.clear()
        monkeypatch.setattr(family_api, "DEMO_IDENTITY_ENABLED", False)
        Base.metadata.drop_all(engine); engine.dispose()


def test_new_member_defaults_and_busy_crud_are_member_scoped(schedule_client):
    client, (actor_id, outsider_id) = schedule_client
    actor = {"X-Demo-Member-ID": str(actor_id)}
    outsider = {"X-Demo-Member-ID": str(outsider_id)}
    preference = client.get("/api/v1/family/scheduling/preferences", headers=actor).json()
    assert preference["mode"] == "busy_time" and preference["availability_enabled"] is True
    assert preference["preferred_call_start"] == "08:00:00" and preference["preferred_call_end"] == "22:00:00"
    body = {"starts_at_local": "2026-12-28T09:00", "ends_at_local": "2026-12-28T10:00", "timezone": "Asia/Kolkata"}
    created = client.post("/api/v1/family/scheduling/busy", headers=actor, json=body)
    assert created.status_code == 201
    confirmed = client.put("/api/v1/family/scheduling/preferences/confirm", headers=actor, json={"timezone": "Asia/Kolkata", "preferred_call_start": "08:00", "preferred_call_end": "22:00", "availability_enabled": False})
    assert confirmed.status_code == 200 and confirmed.json()["mode"] == "busy_time"
    assert confirmed.json()["availability_enabled"] is False
    interval_id = created.json()["id"]
    assert client.delete(f"/api/v1/family/scheduling/busy/{interval_id}", headers=outsider).status_code == 404
    assert client.delete(f"/api/v1/family/scheduling/busy/{interval_id}", headers=actor).status_code == 204


def test_all_day_interval_is_saved_as_local_midnight_to_midnight(schedule_client):
    client, (actor_id, _) = schedule_client
    headers = {"X-Demo-Member-ID": str(actor_id)}
    assert client.put("/api/v1/family/scheduling/preferences/confirm", headers=headers, json={"timezone": "Asia/Kolkata"}).status_code == 200
    result = client.post("/api/v1/family/scheduling/busy", headers=headers, json={
        "starts_at_local": "2026-12-28T13:00", "ends_at_local": "2026-12-28T14:00", "timezone": "Asia/Kolkata", "all_day": True,
    })
    assert result.status_code == 201
    assert result.json()["starts_at"].startswith("2026-12-27T18:30")
    assert result.json()["ends_at"].startswith("2026-12-28T18:30")


def test_common_multilingual_request_returns_reviewable_structured_draft_without_writing(schedule_client):
    client, (actor_id, _) = schedule_client
    headers = {"X-Demo-Member-ID": str(actor_id)}
    response = client.post("/api/v1/family/scheduling/interpret", headers=headers, json={"message": "Kal meri class 10 se 4 baje tak hai"})
    assert response.status_code == 200
    result = response.json()
    assert result["requires_confirmation"] is True
    assert result["selection_method"] == "deterministic_structured_parser"
    assert result["drafts"][0]["start_time"] == "10:00:00"
    assert client.get("/api/v1/family/scheduling/busy", headers=headers).json() == []
