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


@pytest.fixture
def commitment_client(monkeypatch):
    engine = create_engine("sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    with sessions() as db:
        family = models.FamilyCircle(name="Promise circle"); other = models.FamilyCircle(name="Elsewhere")
        db.add_all([family, other]); db.flush()
        owner = models.Member(family_id=family.id, display_name="Asha")
        target = models.Member(family_id=family.id, display_name="Ath")
        similar_target = models.Member(family_id=family.id, display_name="Aruna")
        outsider = models.Member(family_id=other.id, display_name="Asha")
        db.add_all([owner, target, similar_target, outsider]); db.flush()
        event = models.FamilyEvent(family_id=family.id, title="Ath interview", starts_at=datetime.now(timezone.utc) - timedelta(hours=2))
        db.add(event); db.commit()
        ids = {"owner": owner.id, "target": target.id, "similar_target": similar_target.id, "outsider": outsider.id, "family": family.id, "event": event.id}

    def override():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = override
    monkeypatch.setattr(family_api, "DEMO_IDENTITY_ENABLED", True)
    try:
        yield TestClient(app), ids, sessions
    finally:
        app.dependency_overrides.clear()
        monkeypatch.setattr(family_api, "DEMO_IDENTITY_ENABLED", False)
        Base.metadata.drop_all(engine); engine.dispose()


def test_commitment_requires_confirm_endpoint_and_duplicate_active_records_are_rejected(commitment_client):
    client, ids, _ = commitment_client
    owner = {"X-Demo-Member-ID": str(ids["owner"])}
    response = client.post("/api/v1/commitments/confirm", headers=owner, json={"description": "Call Ath after the interview", "target_name": "Ath", "source_event_title": "Ath interview"})
    assert response.status_code == 201
    item = response.json()
    assert item["owner_id"] == str(ids["owner"])
    assert item["target_id"] == str(ids["target"])
    assert item["status"] == "pending"
    assert item["source_event_id"] == str(ids["event"])
    duplicate = client.post("/api/v1/commitments/confirm", headers=owner, json={"description": " call   ath after the interview ", "target_name": "Ath"})
    assert duplicate.status_code == 409


def test_family_isolation_and_owner_only_explicit_completion(commitment_client):
    client, ids, _ = commitment_client
    owner = {"X-Demo-Member-ID": str(ids["owner"])}
    target = {"X-Demo-Member-ID": str(ids["target"])}
    outsider = {"X-Demo-Member-ID": str(ids["outsider"])}
    created = client.post("/api/v1/commitments/confirm", headers=owner, json={"description": "Ask Ath how the interview went", "target_name": "Ath"}).json()
    assert client.post(f"/api/v1/commitments/{created['id']}/fulfilled", headers=target).status_code == 403
    assert client.get("/api/v1/commitments", headers=outsider).json() == []
    assert client.post(f"/api/v1/commitments/{created['id']}/fulfilled", headers=owner).json()["status"] == "fulfilled"
    assert client.post(f"/api/v1/commitments/{created['id']}/fulfilled", headers=owner).status_code == 409


def test_event_relative_commitment_due_state_is_derived_from_source_event(commitment_client):
    client, ids, _ = commitment_client
    owner = {"X-Demo-Member-ID": str(ids["owner"])}
    created = client.post("/api/v1/commitments/confirm", headers=owner, json={
        "description": "Ask Ath about the interview", "target_name": "Ath", "source_event_title": "Ath interview", "event_offset_minutes": 0,
    })
    assert created.status_code == 201
    assert created.json()["is_due"] is True
    assert created.json()["is_overdue"] is False


def test_reminder_action_requires_future_time_and_owner(commitment_client):
    client, ids, _ = commitment_client
    owner = {"X-Demo-Member-ID": str(ids["owner"])}
    target = {"X-Demo-Member-ID": str(ids["target"])}
    created = client.post("/api/v1/commitments/confirm", headers=owner, json={"description": "Call Ath", "target_name": "Ath"}).json()
    assert client.post(f"/api/v1/commitments/{created['id']}/remind-later", headers=target, json={"due_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()}).status_code == 403
    moved = client.post(f"/api/v1/commitments/{created['id']}/remind-later", headers=owner, json={"due_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()})
    assert moved.status_code == 200 and moved.json()["due_at"] is not None


def test_agent_commitment_intent_returns_reviewable_draft_without_database_write(commitment_client):
    from backend.agent.service import AgentService
    from backend.schemas.intent import CommitmentDraft, Intent, IntentResult

    client, ids, sessions = commitment_client
    class FakeIntent:
        def extract(self, text):
            return IntentResult(intents=[Intent.CREATE_COMMITMENT], commitment_drafts=[CommitmentDraft(description="Call Ath after the interview", target_name="Ath", source_event_title="Ath interview", time_reference="tomorrow evening")])
    class FakePrism:
        def classify(self, text):
            from backend.services.prism_service import classify_fallback
            return classify_fallback(text)
    with sessions() as db:
        actor = db.get(models.Member, ids["owner"])
        result = AgentService(db, actor, intent_service=FakeIntent(), llm_service=object(), prism_service=FakePrism()).run("I promised to call Ath after the interview")
        assert result["commitment_draft"]["target_name"] == "Ath"
        assert result["commitment_draft"]["target_resolution"] == "resolved"
        assert result["commitment_draft"]["due_at"] is not None
        assert result["trace"][-1]["status"] == "review_required"
        assert db.scalar(select(models.FamilyCommitment.id)) is None


def _extract_commitment_for_target(sessions, ids, target_name):
    from backend.agent.service import AgentService
    from backend.schemas.intent import CommitmentDraft, Intent, IntentResult

    class FakeIntent:
        def extract(self, text):
            return IntentResult(intents=[Intent.CREATE_COMMITMENT], commitment_drafts=[CommitmentDraft(description="Call after the interview", target_name=target_name)])
    class FakePrism:
        def classify(self, text):
            from backend.services.prism_service import classify_fallback
            return classify_fallback(text)
    with sessions() as db:
        actor = db.get(models.Member, ids["owner"])
        return AgentService(db, actor, intent_service=FakeIntent(), llm_service=object(), prism_service=FakePrism()).run("I promised to call someone")


def test_agent_unknown_commitment_target_requires_family_member_clarification(commitment_client):
    _, ids, sessions = commitment_client
    result = _extract_commitment_for_target(sessions, ids, "Mani")
    draft = result["commitment_draft"]
    assert draft["target_resolution"] == "unknown"
    assert draft["target_name"] is None
    assert {item["display_name"] for item in draft["target_candidates"]} == {"Ath", "Aruna"}
    assert "could not find Mani" in result["response_text"]
    assert result["trace"][-1]["status"] == "clarification"


def test_agent_ambiguous_commitment_target_requires_selection(commitment_client):
    _, ids, sessions = commitment_client
    result = _extract_commitment_for_target(sessions, ids, "A")
    draft = result["commitment_draft"]
    assert draft["target_resolution"] == "ambiguous"
    assert draft["target_name"] is None
    assert {item["display_name"] for item in draft["target_candidates"]} == {"Aruna", "Ath"}
    assert "more than one" in result["response_text"]


def test_commitment_confirmation_requires_a_unique_family_target(commitment_client):
    client, ids, _ = commitment_client
    owner = {"X-Demo-Member-ID": str(ids["owner"])}
    missing = client.post("/api/v1/commitments/confirm", headers=owner, json={"description": "Ask about the exam", "target_name": "Not in family"})
    assert missing.status_code == 422
