import uuid
import json
from pathlib import Path
import base64
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import models
from backend.agent.service import AgentService
from backend.agent.tools import CommonAvailabilityArgs, FamilyToolbox, intersect_intervals, parse_preference, resolve_time_preference
from backend.api import agent as agent_api, family as family_api
from backend.api.dependencies import get_voice_service
from backend.db import Base, get_db
from backend.main import app, rate_limiter
from backend.schemas.intent import AvailabilityUpdate, CallRequest, Intent, IntentResult
from backend.scheduling_preferences import initialize_member_schedule


class FakeIntentService:
    def __init__(self, result=None, error=None):
        self.result = result or IntentResult(intents=[Intent.REQUEST_CALL], call_requests=[CallRequest(target="Ravi")])
        self.error = error

    def extract(self, _message):
        if self.error:
            raise self.error
        return self.result


class FakeLLM:
    class Client:
        class Chat:
            pass
        chat = Chat()
    client = Client()

    def generate(self, user_message, system_prompt):
        assert "private transcript" not in user_message.lower()
        return "Ask Ravi how his garden is growing."


@pytest.fixture
def agent_db(monkeypatch):
    with rate_limiter._lock:
        rate_limiter._entries.clear()
    engine = create_engine("sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    now = datetime.now(timezone.utc)
    start = (now + timedelta(days=2)).replace(second=0, microsecond=0)
    with sessions() as db:
        family = models.FamilyCircle(name="Agent demo")
        other_family = models.FamilyCircle(name="Other demo")
        db.add_all([family, other_family])
        db.flush()
        actor = models.Member(family_id=family.id, display_name="Dev", role=models.MemberRole.ADMIN)
        target = models.Member(family_id=family.id, display_name="Ravi")
        outsider = models.Member(family_id=other_family.id, display_name="Ravi")
        db.add_all([actor, target, outsider])
        db.flush()
        db.add_all([
            models.AvailabilitySlot(family_id=family.id, member_id=actor.id, starts_at=start, ends_at=start + timedelta(hours=1), confirmed=True),
            models.AvailabilitySlot(family_id=family.id, member_id=target.id, starts_at=start + timedelta(minutes=10), ends_at=start + timedelta(hours=1), confirmed=True),
            models.FamilyUpdate(family_id=family.id, author_id=target.id, content="Ravi planted tomatoes.", status=models.UpdateStatus.APPROVED),
            models.FamilyEvent(family_id=family.id, title="Ravi's recital", starts_at=start + timedelta(days=1)),
        ])
        db.commit()
        ids = {"actor": actor.id, "target": target.id, "outsider": outsider.id, "family": family.id, "start": start}

    def override_db():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    monkeypatch.setattr(family_api, "DEMO_IDENTITY_ENABLED", True)
    monkeypatch.setattr(agent_api, "AgentService", lambda db, actor: AgentService(db, actor, intent_service=FakeIntentService(), llm_service=FakeLLM(), now=now))
    try:
        yield sessions, ids
    finally:
        app.dependency_overrides.clear()
        monkeypatch.setattr(family_api, "DEMO_IDENTITY_ENABLED", False)
        Base.metadata.drop_all(engine)
        engine.dispose()


def client_for(member_id):
    return TestClient(app), {"X-Demo-Member-ID": str(member_id)}


def test_call_request_waits_for_explicit_approval_and_notifies_only_after(agent_db):
    sessions, ids = agent_db
    client, headers = client_for(ids["actor"])
    response = client.post("/api/v1/agent/interactions", headers=headers, json={"message": "private transcript: call Ravi"})
    assert response.status_code == 200
    action_id = response.json()["pending_action"]["id"]
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(models.PendingAgentAction)) == 1
        assert db.scalar(select(func.count()).select_from(models.CallProposal)) == 0
        assert db.scalar(select(func.count()).select_from(models.Notification)) == 0
    approved = client.post(f"/api/v1/agent/actions/{action_id}/decision", headers=headers, json={"approved": True})
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    recipient, recipient_headers = client_for(ids["target"])
    incoming = recipient.get("/api/v1/agent/call-proposals", headers=recipient_headers)
    assert len(incoming.json()) == 1
    notices = recipient.get("/api/v1/agent/notifications", headers=recipient_headers).json()
    assert len(notices) == 1
    assert "private transcript" not in notices[0]["content"].lower()


def test_no_overlapping_availability_creates_no_action(agent_db):
    sessions, ids = agent_db
    with sessions() as db:
        db.execute(select(models.AvailabilitySlot))
        db.query(models.AvailabilitySlot).filter(models.AvailabilitySlot.member_id == ids["actor"]).update({"confirmed": False})
        db.add(models.MemberSchedulingPreference(member_id=ids["actor"], family_id=ids["family"], mode=models.SchedulingMode.BUSY_TIME, timezone="Asia/Kolkata", availability_enabled=False, confirmed_at=datetime.now(timezone.utc)))
        db.commit()
    client, headers = client_for(ids["actor"])
    result = client.post("/api/v1/agent/interactions", headers=headers, json={"message": "call Ravi"}).json()
    assert result["pending_action"] is None
    assert "could not find" in result["response_text"]


def test_new_busy_time_members_can_coordinate_without_manual_availability():
    engine = create_engine("sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    now = datetime(2026, 12, 27, 10, tzinfo=timezone.utc)
    with sessions() as db:
        family = models.FamilyCircle(name="Default time family"); db.add(family); db.flush()
        actor = models.Member(family_id=family.id, display_name="Asha")
        target = models.Member(family_id=family.id, display_name="Ravi")
        db.add_all([actor, target]); db.flush()
        initialize_member_schedule(db, actor, "Asia/Kolkata")
        initialize_member_schedule(db, target, "Asia/Kolkata")
        db.flush()
        assert db.scalar(select(func.count()).select_from(models.AvailabilitySlot)) == 0
        service = AgentService(db, actor, intent_service=FakeIntentService(), llm_service=FakeLLM(), now=now)
        result = service.run("I would like to call Ravi")
        assert result["pending_action"] is not None
        assert result["pending_action"]["target_name"] == "Ravi"
        assert db.scalar(select(func.count()).select_from(models.PendingAgentAction)) == 1
    Base.metadata.drop_all(engine)
    engine.dispose()


def test_unsupported_relative_preference_requests_clarification_without_action(monkeypatch, agent_db):
    """Regression for the live smoke input: the parser does not guess 'in two days'."""
    sessions, ids = agent_db
    extracted = FakeIntentService(IntentResult(
        intents=[Intent.REQUEST_CALL],
        call_requests=[CallRequest(target="Ravi", preferred_time="in two days")],
    ))
    monkeypatch.setattr(agent_api, "AgentService", lambda db, actor: AgentService(db, actor, intent_service=extracted, llm_service=FakeLLM()))
    client, headers = client_for(ids["actor"])
    result = client.post("/api/v1/agent/interactions", headers=headers, json={"message": "Call Ravi in two days"}).json()
    assert result["pending_action"] is None
    assert "give a date" in result["response_text"]
    assert result["intents"]["call_requests"][0]["preferred_time"] == "in two days"
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(models.PendingAgentAction)) == 0


def test_call_without_preference_proposes_next_mutually_available_slot(agent_db):
    """An omitted preference searches shared slots; it does not require a date."""
    _, ids = agent_db
    client, headers = client_for(ids["actor"])
    result = client.post("/api/v1/agent/interactions", headers=headers, json={"message": "Call Ravi"}).json()
    assert result["pending_action"] is not None
    assert datetime.fromisoformat(result["pending_action"]["starts_at"]).astimezone(timezone.utc) == (ids["start"] + timedelta(minutes=10)).astimezone(timezone.utc)


def test_exact_iso_date_and_time_selects_slot_inside_shared_availability(agent_db):
    sessions, ids = agent_db
    from zoneinfo import ZoneInfo
    desired = ids["start"] + timedelta(minutes=20)
    local = desired.astimezone(ZoneInfo("Asia/Kolkata"))
    extracted = FakeIntentService(IntentResult(
        intents=[Intent.REQUEST_CALL],
        call_requests=[CallRequest(target="Ravi", preferred_time=f"{local:%Y-%m-%d} at {local:%H:%M} Asia/Kolkata")],
    ))
    with sessions() as db:
        actor = db.get(models.Member, ids["actor"])
        result = AgentService(db, actor, intent_service=extracted, llm_service=FakeLLM()).run("Call Ravi at an exact time")
    assert result["pending_action"] is not None
    assert datetime.fromisoformat(result["pending_action"]["starts_at"]).astimezone(timezone.utc) == desired.astimezone(timezone.utc)


def test_ambiguous_family_member_name_requests_clarification(monkeypatch, agent_db):
    sessions, ids = agent_db
    with sessions() as db:
        db.add_all([models.Member(family_id=ids["family"], display_name="Ravi Kumar"), models.Member(family_id=ids["family"], display_name="Ravi Shah")])
        db.commit()
    ambiguous_intent = FakeIntentService(IntentResult(intents=[Intent.REQUEST_CALL], call_requests=[CallRequest(target="Rav")]))
    monkeypatch.setattr(agent_api, "AgentService", lambda db, actor: AgentService(db, actor, intent_service=ambiguous_intent, llm_service=FakeLLM()))
    client, headers = client_for(ids["actor"])
    result = client.post("/api/v1/agent/interactions", headers=headers, json={"message": "call Ravi"}).json()
    assert result["pending_action"] is None
    assert "more than one" in result["response_text"]


def test_cross_family_action_rejected(agent_db):
    _, ids = agent_db
    client, headers = client_for(ids["actor"])
    action = client.post("/api/v1/agent/interactions", headers=headers, json={"message": "call Ravi"}).json()["pending_action"]
    outsider, outsider_headers = client_for(ids["outsider"])
    response = outsider.post(f"/api/v1/agent/actions/{action['id']}/decision", headers=outsider_headers, json={"approved": True})
    assert response.status_code == 404


def test_same_family_non_requester_cannot_approve_action(agent_db):
    _, ids = agent_db
    requester, headers = client_for(ids["actor"])
    action = requester.post("/api/v1/agent/interactions", headers=headers, json={"message": "call Ravi"}).json()["pending_action"]
    recipient, recipient_headers = client_for(ids["target"])
    response = recipient.post(f"/api/v1/agent/actions/{action['id']}/decision", headers=recipient_headers, json={"approved": True})
    assert response.status_code == 403


def test_rejection_and_duplicate_approval_are_one_shot(agent_db):
    _, ids = agent_db
    client, headers = client_for(ids["actor"])
    action = client.post("/api/v1/agent/interactions", headers=headers, json={"message": "call Ravi"}).json()["pending_action"]
    rejected = client.post(f"/api/v1/agent/actions/{action['id']}/decision", headers=headers, json={"approved": False})
    assert rejected.status_code == 200 and rejected.json()["status"] == "rejected"
    replay = client.post(f"/api/v1/agent/actions/{action['id']}/decision", headers=headers, json={"approved": True})
    assert replay.status_code == 409


def test_stale_availability_prevents_approval(agent_db):
    sessions, ids = agent_db
    client, headers = client_for(ids["actor"])
    action = client.post("/api/v1/agent/interactions", headers=headers, json={"message": "call Ravi"}).json()["pending_action"]
    with sessions() as db:
        db.add(models.MemberSchedulingPreference(member_id=ids["target"], family_id=ids["family"], mode=models.SchedulingMode.BUSY_TIME, timezone="Asia/Kolkata", availability_enabled=False, confirmed_at=datetime.now(timezone.utc)))
        db.commit()
    response = client.post(f"/api/v1/agent/actions/{action['id']}/decision", headers=headers, json={"approved": True})
    assert response.status_code == 409


def test_agent_busy_schedule_request_returns_draft_without_persisting(agent_db):
    sessions, ids = agent_db
    with sessions() as db:
        actor = db.get(models.Member, ids["actor"])
        intent = IntentResult(intents=[Intent.UPDATE_AVAILABILITY], availability=[AvailabilityUpdate(time_reference="every weekday 9 AM to 4 PM")])
        result = AgentService(db, actor, intent_service=FakeIntentService(result=intent), llm_service=FakeLLM(), now=datetime(2026, 12, 26, tzinfo=timezone.utc)).run("I have college every weekday from 9 AM to 4 PM")
        assert result["schedule_draft"]["recurrence_weekdays"] == [0, 1, 2, 3, 4]
        assert result["schedule_draft"]["start_time"] == "09:00:00"
        assert any(step["node"] == "draft_busy_schedule" and step["status"] == "review_required" for step in result["trace"])
        assert db.scalar(select(models.BusyInterval.id)) is None


def test_approval_accepts_exact_time_later_than_first_two_slots_in_overlap(monkeypatch, agent_db):
    sessions, ids = agent_db
    from zoneinfo import ZoneInfo
    desired = ids["start"] + timedelta(minutes=40)
    local = desired.astimezone(ZoneInfo("Asia/Kolkata"))
    extracted = FakeIntentService(IntentResult(
        intents=[Intent.REQUEST_CALL],
        call_requests=[CallRequest(target="Ravi", preferred_time=f"{local:%Y-%m-%d} at {local:%H:%M} Asia/Kolkata")],
    ))
    monkeypatch.setattr(agent_api, "AgentService", lambda db, actor: AgentService(db, actor, intent_service=extracted, llm_service=FakeLLM()))
    client, headers = client_for(ids["actor"])
    action = client.post("/api/v1/agent/interactions", headers=headers, json={"message": "call Ravi at an exact time"}).json()["pending_action"]
    assert datetime.fromisoformat(action["starts_at"]).astimezone(timezone.utc) == desired.astimezone(timezone.utc)
    approved = client.post(f"/api/v1/agent/actions/{action['id']}/decision", headers=headers, json={"approved": True})
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"


def test_only_recipient_can_respond_to_invitation(agent_db):
    _, ids = agent_db
    requester, requester_headers = client_for(ids["actor"])
    action = requester.post("/api/v1/agent/interactions", headers=requester_headers, json={"message": "call Ravi"}).json()["pending_action"]
    requester.post(f"/api/v1/agent/actions/{action['id']}/decision", headers=requester_headers, json={"approved": True})
    proposals = requester.get("/api/v1/agent/call-proposals?direction=outgoing", headers=requester_headers).json()
    response = requester.post(f"/api/v1/agent/call-proposals/{proposals[0]['id']}/response", headers=requester_headers, json={"response": "accept"})
    assert response.status_code == 403


@pytest.mark.parametrize(
    ("choice", "expected"),
    [("accept", "confirmed"), ("decline", "declined"), ("request_reschedule", "reschedule_requested")],
)
def test_recipient_can_accept_decline_or_request_reschedule(agent_db, choice, expected):
    _, ids = agent_db
    requester, requester_headers = client_for(ids["actor"])
    action = requester.post("/api/v1/agent/interactions", headers=requester_headers, json={"message": "call Ravi"}).json()["pending_action"]
    approved = requester.post(f"/api/v1/agent/actions/{action['id']}/decision", headers=requester_headers, json={"approved": True})
    assert approved.status_code == 200
    recipient, recipient_headers = client_for(ids["target"])
    proposal = recipient.get("/api/v1/agent/call-proposals", headers=recipient_headers).json()[0]
    response = recipient.post(f"/api/v1/agent/call-proposals/{proposal['id']}/response", headers=recipient_headers, json={"response": choice})
    assert response.status_code == 200
    assert response.json()["status"] == expected


def test_reschedule_request_can_be_withdrawn_by_accepting_original_call(agent_db):
    _, ids = agent_db
    requester, requester_headers = client_for(ids["actor"])
    action = requester.post("/api/v1/agent/interactions", headers=requester_headers, json={"message": "call Ravi"}).json()["pending_action"]
    requester.post(f"/api/v1/agent/actions/{action['id']}/decision", headers=requester_headers, json={"approved": True})
    proposal = requester.get("/api/v1/agent/call-proposals?direction=outgoing", headers=requester_headers).json()[0]
    recipient, recipient_headers = client_for(ids["target"])
    requested = recipient.post(f"/api/v1/agent/call-proposals/{proposal['id']}/response", headers=recipient_headers, json={"response": "request_reschedule"})
    assert requested.json()["status"] == "reschedule_requested"
    accepted = recipient.post(f"/api/v1/agent/call-proposals/{proposal['id']}/response", headers=recipient_headers, json={"response": "accept"})
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "confirmed"
    repeated = recipient.post(f"/api/v1/agent/call-proposals/{proposal['id']}/response", headers=recipient_headers, json={"response": "request_reschedule"})
    assert repeated.status_code == 409


def test_reschedule_request_can_be_declined(agent_db):
    _, ids = agent_db
    requester, requester_headers = client_for(ids["actor"])
    action = requester.post("/api/v1/agent/interactions", headers=requester_headers, json={"message": "call Ravi"}).json()["pending_action"]
    requester.post(f"/api/v1/agent/actions/{action['id']}/decision", headers=requester_headers, json={"approved": True})
    proposal = requester.get("/api/v1/agent/call-proposals?direction=outgoing", headers=requester_headers).json()[0]
    recipient, recipient_headers = client_for(ids["target"])
    recipient.post(f"/api/v1/agent/call-proposals/{proposal['id']}/response", headers=recipient_headers, json={"response": "request_reschedule"})
    declined = recipient.post(f"/api/v1/agent/call-proposals/{proposal['id']}/response", headers=recipient_headers, json={"response": "decline"})
    assert declined.status_code == 200
    assert declined.json()["status"] == "declined"


def test_recipient_revised_time_requires_approval_and_preserves_proposal_history(monkeypatch, agent_db):
    sessions, ids = agent_db
    from zoneinfo import ZoneInfo
    desired = ids["start"] + timedelta(minutes=40)
    local = desired.astimezone(ZoneInfo("Asia/Kolkata"))
    requester, requester_headers = client_for(ids["actor"])
    initial_action = requester.post("/api/v1/agent/interactions", headers=requester_headers, json={"message": "call Ravi"}).json()["pending_action"]
    requester.post(f"/api/v1/agent/actions/{initial_action['id']}/decision", headers=requester_headers, json={"approved": True})
    original = requester.get("/api/v1/agent/call-proposals?direction=outgoing", headers=requester_headers).json()[0]
    recipient, recipient_headers = client_for(ids["target"])
    invalid_state = requester.post(f"/api/v1/agent/call-proposals/{original['id']}/reschedule", headers=requester_headers, json={"message": "call Ravi"})
    assert invalid_state.status_code == 409
    recipient.post(f"/api/v1/agent/call-proposals/{original['id']}/response", headers=recipient_headers, json={"response": "request_reschedule"})
    outsider_client, outsider_headers = client_for(ids["outsider"])
    unauthorized = outsider_client.post(f"/api/v1/agent/call-proposals/{original['id']}/reschedule", headers=outsider_headers, json={"message": "call Dev"})
    assert unauthorized.status_code == 404
    with sessions() as db:
        nonparticipant = models.Member(family_id=ids["family"], display_name="Sita")
        db.add(nonparticipant)
        db.commit()
        nonparticipant_id = nonparticipant.id
    same_family_client, same_family_headers = client_for(nonparticipant_id)
    forbidden = same_family_client.post(f"/api/v1/agent/call-proposals/{original['id']}/reschedule", headers=same_family_headers, json={"message": "call Dev"})
    assert forbidden.status_code == 403

    revised_intent = FakeIntentService(IntentResult(
        intents=[Intent.REQUEST_CALL],
        call_requests=[CallRequest(target="Dev", preferred_time=f"{local:%Y-%m-%d} at {local:%H:%M} Asia/Kolkata")],
    ))
    monkeypatch.setattr(agent_api, "AgentService", lambda db, actor, reschedule_of_id=None: AgentService(db, actor, intent_service=revised_intent, llm_service=FakeLLM(), reschedule_of_id=reschedule_of_id))
    prepared = recipient.post(f"/api/v1/agent/call-proposals/{original['id']}/reschedule", headers=recipient_headers, json={"message": "I can speak with Dev at this time"})
    assert prepared.status_code == 200
    action = prepared.json()["pending_action"]
    assert action["reschedule_of_id"] == original["id"]
    with sessions() as db:
        assert db.get(models.CallProposal, uuid.UUID(original["id"])).status == models.ProposalStatus.RESCHEDULE_REQUESTED
        assert db.scalar(select(func.count()).select_from(models.CallProposal)) == 1

    approved = recipient.post(f"/api/v1/agent/actions/{action['id']}/decision", headers=recipient_headers, json={"approved": True})
    assert approved.status_code == 200
    revised = approved.json()["proposal"]
    assert revised["reschedule_of_id"] == original["id"]
    assert revised["requester_id"] == str(ids["target"])
    assert revised["target_id"] == str(ids["actor"])
    with sessions() as db:
        old = db.get(models.CallProposal, uuid.UUID(original["id"]))
        new = db.get(models.CallProposal, uuid.UUID(revised["id"]))
        assert old.status == models.ProposalStatus.SUPERSEDED
        assert new.status == models.ProposalStatus.PROPOSED
        assert new.reschedule_of_id == old.id
        notice = db.scalar(select(models.Notification).where(models.Notification.member_id == ids["actor"], models.Notification.content.contains("revised time")))
        assert notice is not None and "revised time" in notice.content

    duplicate_intent = FakeIntentService(IntentResult(
        intents=[Intent.REQUEST_CALL],
        call_requests=[CallRequest(target="Ravi", preferred_time=f"{local:%Y-%m-%d} at {local:%H:%M} Asia/Kolkata")],
    ))
    monkeypatch.setattr(agent_api, "AgentService", lambda db, actor: AgentService(db, actor, intent_service=duplicate_intent, llm_service=FakeLLM()))
    duplicate = requester.post("/api/v1/agent/interactions", headers=requester_headers, json={"message": "call Ravi at that time"}).json()
    assert duplicate["pending_action"] is None
    assert "already an active invitation" in duplicate["response_text"]


def test_confirmed_call_cancellation_is_participant_only_upcoming_and_notifies(agent_db):
    sessions, ids = agent_db
    requester, requester_headers = client_for(ids["actor"])
    action = requester.post("/api/v1/agent/interactions", headers=requester_headers, json={"message": "call Ravi"}).json()["pending_action"]
    requester.post(f"/api/v1/agent/actions/{action['id']}/decision", headers=requester_headers, json={"approved": True})
    proposal = requester.get("/api/v1/agent/call-proposals?direction=outgoing", headers=requester_headers).json()[0]
    recipient, recipient_headers = client_for(ids["target"])
    not_confirmed = requester.post(f"/api/v1/agent/call-proposals/{proposal['id']}/cancel", headers=requester_headers)
    assert not_confirmed.status_code == 409
    recipient.post(f"/api/v1/agent/call-proposals/{proposal['id']}/response", headers=recipient_headers, json={"response": "accept"})
    with sessions() as db:
        outsider = models.Member(family_id=ids["family"], display_name="Sita")
        db.add(outsider)
        db.commit()
        outsider_id = outsider.id
    outsider_client, outsider_headers = client_for(outsider_id)
    unauthorized = outsider_client.post(f"/api/v1/agent/call-proposals/{proposal['id']}/cancel", headers=outsider_headers)
    assert unauthorized.status_code == 403
    cancelled = recipient.post(f"/api/v1/agent/call-proposals/{proposal['id']}/cancel", headers=recipient_headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    duplicate = requester.post(f"/api/v1/agent/call-proposals/{proposal['id']}/cancel", headers=requester_headers)
    assert duplicate.status_code == 409
    with sessions() as db:
        notice = db.scalar(select(models.Notification).where(models.Notification.member_id == ids["actor"], models.Notification.content.contains("cancelled")))
        assert notice is not None and "cancelled" in notice.content


def test_past_confirmed_call_cannot_be_cancelled(agent_db):
    sessions, ids = agent_db
    requester, requester_headers = client_for(ids["actor"])
    action = requester.post("/api/v1/agent/interactions", headers=requester_headers, json={"message": "call Ravi"}).json()["pending_action"]
    requester.post(f"/api/v1/agent/actions/{action['id']}/decision", headers=requester_headers, json={"approved": True})
    proposal = requester.get("/api/v1/agent/call-proposals?direction=outgoing", headers=requester_headers).json()[0]
    recipient, recipient_headers = client_for(ids["target"])
    recipient.post(f"/api/v1/agent/call-proposals/{proposal['id']}/response", headers=recipient_headers, json={"response": "accept"})
    with sessions() as db:
        call = db.get(models.CallProposal, uuid.UUID(proposal["id"]))
        call.proposed_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    cancelled = requester.post(f"/api/v1/agent/call-proposals/{proposal['id']}/cancel", headers=requester_headers)
    assert cancelled.status_code == 409


def test_revised_time_endpoint_shares_paid_agent_rate_limit_across_proposals(agent_db):
    client = TestClient(app)
    first_id = uuid.uuid4()
    second_id = uuid.uuid4()
    for _ in range(20):
        response = client.post(f"/api/v1/agent/call-proposals/{first_id}/reschedule", json={"message": "call Ravi"})
        assert response.status_code == 401
    blocked = client.post(f"/api/v1/agent/call-proposals/{second_id}/reschedule", json={"message": "call Ravi"})
    assert blocked.status_code == 429


def test_already_active_invitation_is_not_proposed_twice(agent_db):
    _, ids = agent_db
    client, headers = client_for(ids["actor"])
    first = client.post("/api/v1/agent/interactions", headers=headers, json={"message": "call Ravi"}).json()["pending_action"]
    client.post(f"/api/v1/agent/actions/{first['id']}/decision", headers=headers, json={"approved": True})
    second = client.post("/api/v1/agent/interactions", headers=headers, json={"message": "call Ravi"}).json()
    assert second["pending_action"] is None
    assert "already an active invitation" in second["response_text"]


def test_unsupported_intent_does_not_write(monkeypatch, agent_db):
    sessions, ids = agent_db
    monkeypatch.setattr(agent_api, "AgentService", lambda db, actor: AgentService(db, actor, intent_service=FakeIntentService(IntentResult(intents=[Intent.UNKNOWN])), llm_service=FakeLLM()))
    client, headers = client_for(ids["actor"])
    response = client.post("/api/v1/agent/interactions", headers=headers, json={"message": "tell me a joke"})
    assert response.status_code == 200
    assert response.json()["pending_action"] is None
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(models.PendingAgentAction)) == 0


def test_multiple_intents_are_preserved(agent_db):
    _, ids = agent_db
    mixed = IntentResult(intents=[Intent.SHARE_UPDATE, Intent.REQUEST_CALL], call_requests=[CallRequest(target="Ravi")])
    agent = AgentService(agent_db[0](), models.Member(id=ids["actor"], family_id=ids["family"], display_name="Dev"), intent_service=FakeIntentService(mixed), llm_service=FakeLLM())
    result = agent.run("I planted herbs and want to call Ravi")
    assert result["intents"]["intents"] == ["share_update", "request_call"]
    assert result["pending_action"] is not None


def test_sarvam_failure_is_bounded_and_does_not_write(monkeypatch, agent_db):
    sessions, ids = agent_db
    monkeypatch.setattr(agent_api, "AgentService", lambda db, actor: AgentService(db, actor, intent_service=FakeIntentService(error=RuntimeError("secret provider details")), llm_service=FakeLLM()))
    client, headers = client_for(ids["actor"])
    response = client.post("/api/v1/agent/interactions", headers=headers, json={"message": "call Ravi"})
    assert response.status_code == 200
    assert "secret provider details" not in response.text
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(models.PendingAgentAction)) == 0


def test_native_sarvam_read_tool_call_is_allowlisted_and_validated(agent_db):
    sessions, ids = agent_db
    class NativeClient:
        def __init__(self):
            self.calls = []
        def completions(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                call = {"id": "tool-1", "type": "function", "function": {"name": "read_family_updates", "arguments": json.dumps({"limit": 2})}}
                message = SimpleNamespace(tool_calls=[SimpleNamespace(model_dump=lambda: call)], content=None)
            else:
                message = SimpleNamespace(tool_calls=[], content="Ravi planted tomatoes recently.")
            return SimpleNamespace(choices=[SimpleNamespace(message=message)])
    native = FakeLLM()
    native.client.chat = NativeClient()
    with sessions() as db:
        actor = db.get(models.Member, ids["actor"])
        agent = AgentService(db, actor, intent_service=FakeIntentService(IntentResult(intents=[Intent.ASK_FAMILY_INFO])), llm_service=native)
        result = agent.run("What has Ravi been up to?")
    assert "planted tomatoes" in result["response_text"]
    assert len(native.client.chat.calls) == 2
    assert native.client.chat.calls[0]["tool_choice"] == "required"
    assert native.client.chat.calls[0]["model"] == "sarvam-105b-conversations"
    assert native.client.chat.calls[0]["parallel_tool_calls"] is False
    assert native.client.chat.calls[0]["tools"][0]["type"] == "function"
    offered = {item["function"]["name"] for item in native.client.chat.calls[0]["tools"]}
    assert {"read_family_updates", "read_family_events", "list_family_members"} <= offered
    tool_message = native.client.chat.calls[1]["messages"][-1]
    assert tool_message["role"] == "tool"
    assert "Ravi planted tomatoes." in tool_message["content"]
    assert any("route=query" in step.get("detail", "") for step in result["trace"])
    assert any("selection_mode=native_function_call; tool=read_family_updates; validation=passed; execution=completed" in step.get("detail", "") for step in result["trace"])


def test_native_request_failure_uses_labeled_validated_json_fallback(agent_db):
    sessions, ids = agent_db
    class BadRequest(Exception):
        status_code = 400
    class FallbackClient:
        def __init__(self):
            self.calls = []
        def completions(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                assert kwargs["tool_choice"] == "required"
                raise BadRequest("synthetic invalid request")
            if len(self.calls) == 2:
                assert kwargs["response_format"] == {"type": "json_object"}
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
                    content=json.dumps({"tool_name": "read_family_updates", "arguments": {"limit": 1}}), tool_calls=[]
                ))])
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="Ravi planted tomatoes.", tool_calls=[]))])
    llm = FakeLLM()
    llm.client.chat = FallbackClient()
    with sessions() as db:
        actor = db.get(models.Member, ids["actor"])
        agent = AgentService(db, actor, intent_service=FakeIntentService(IntentResult(intents=[Intent.ASK_FAMILY_INFO])), llm_service=llm)
        result = agent.run("What update did Ravi share?")
    step = next(item for item in result["trace"] if item["node"] == "answer_family_query")
    assert step["status"] == "ok"
    assert "selection_mode=structured_json_fallback" in step["detail"]
    assert "native_request_status=400" in step["detail"]
    assert "tool=read_family_updates" in step["detail"]
    assert "planted tomatoes" in result["response_text"]
    assert len(llm.client.chat.calls) == 3


def test_required_native_read_tool_without_tool_call_is_reported_as_failure(agent_db):
    sessions, ids = agent_db
    class NoToolClient:
        def completions(self, **kwargs):
            assert kwargs["tool_choice"] == "required"
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(tool_calls=[], content="text only"))])
    llm = FakeLLM()
    llm.client.chat = NoToolClient()
    with sessions() as db:
        actor = db.get(models.Member, ids["actor"])
        agent = AgentService(db, actor, intent_service=FakeIntentService(IntentResult(intents=[Intent.ASK_FAMILY_INFO])), llm_service=llm)
        result = agent.run("What update did Ravi share?")
    assert "could not retrieve" in result["response_text"]
    assert any("route=query" in step.get("detail", "") for step in result["trace"])
    assert any("stage=tool_call_presence" in step.get("detail", "") for step in result["trace"])


def test_modified_pending_action_arguments_are_rejected(agent_db):
    sessions, ids = agent_db
    client, headers = client_for(ids["actor"])
    action = client.post("/api/v1/agent/interactions", headers=headers, json={"message": "call Ravi"}).json()["pending_action"]
    with sessions() as db:
        row = db.get(models.PendingAgentAction, uuid.UUID(action["id"]))
        row.proposed_at = row.proposed_at + timedelta(minutes=15)
        db.commit()
    response = client.post(f"/api/v1/agent/actions/{action['id']}/decision", headers=headers, json={"approved": True})
    assert response.status_code == 409


def test_voice_agent_returns_private_audio_and_cleans_temporary_files(monkeypatch, agent_db):
    _, ids = agent_db
    paths = []
    class FakeSTT:
        def transcribe(self, path, language_code):
            assert language_code == "hi-IN" and Path(path).is_file()
            paths.append(path)
            return "call Ravi, private transcript"
    class FakeTTS:
        def synthesize(self, text, output_path, language_code, speaker):
            Path(output_path).write_bytes(b"private-response-wav")
            paths.append(output_path)
            return output_path
    class FakeVoice:
        stt = FakeSTT()
        tts = FakeTTS()
    monkeypatch.setattr(agent_api, "AgentService", lambda db, actor: SimpleNamespace(run=lambda message: {
        "response_text": "Would you like to send a call invitation?",
        "intents": {"intents": ["request_call"]}, "pending_action": None, "trace": [],
    }))
    app.dependency_overrides[get_voice_service] = lambda: FakeVoice()
    try:
        client, headers = client_for(ids["actor"])
        response = client.post("/api/v1/agent/interactions/voice", headers=headers, files={"file": ("recording.webm", b"\x1aE\xdf\xa3\x42\x86\x81\x01\x1f\x43\xb6\x75\x84\x81\x00\x00\xa3\x84\x81\x00\x00\x00", "audio/webm;codecs=opus")})
        assert response.status_code == 200
        assert response.json()["transcript"] == "call Ravi, private transcript"
        assert base64.b64decode(response.json()["response_audio_base64"]) == b"private-response-wav"
        assert all(not Path(path).exists() for path in paths)
    finally:
        app.dependency_overrides.pop(get_voice_service, None)


def test_interval_intersection_handles_multiple_intervals_and_past_slots():
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    left = [(now - timedelta(hours=1), now + timedelta(minutes=10)), (now + timedelta(hours=1), now + timedelta(hours=2))]
    right = [(now + timedelta(minutes=5), now + timedelta(minutes=30)), (now + timedelta(hours=1, minutes=30), now + timedelta(hours=3))]
    slots = intersect_intervals(left, right, now=now)
    assert slots and all(start >= now and end - start == timedelta(minutes=15) for start, end in slots)
    assert slots[0][0] == now + timedelta(hours=1, minutes=30)


def test_ambiguous_preference_asks_for_clarification():
    from zoneinfo import ZoneInfo
    resolved = resolve_time_preference("tomorrow maybe evening", now=datetime.now(timezone.utc), family_timezone=ZoneInfo("Asia/Kolkata"))
    assert resolved.ambiguous


def test_exact_date_time_with_family_timezone_from_live_intent_is_accepted():
    from zoneinfo import ZoneInfo
    resolved = resolve_time_preference(
        "2026-12-27 at 18:30 Asia/Kolkata",
        now=datetime(2026, 12, 26, 10, 46, tzinfo=timezone.utc),
        family_timezone=ZoneInfo("Asia/Kolkata"),
    )
    assert (resolved.day, resolved.exact_minute, resolved.ambiguous) == (datetime(2026, 12, 27).date(), 18 * 60 + 30, False)


def test_unknown_or_unresolved_timezone_does_not_guess():
    from zoneinfo import ZoneInfo
    resolved = resolve_time_preference(
        "2026-12-27 at 18:30 Mars/Olympus",
        now=datetime(2026, 12, 26, 10, 46, tzinfo=timezone.utc),
        family_timezone=ZoneInfo("Asia/Kolkata"),
    )
    assert resolved.ambiguous


def test_scheduling_windows_are_configurable():
    from zoneinfo import ZoneInfo
    resolved = resolve_time_preference(
        "today evening", now=datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc),
        family_timezone=ZoneInfo("Asia/Kolkata"), windows={"morning": (300, 700), "evening": (18 * 60, 22 * 60), "night": (21 * 60, 24 * 60)},
    )
    assert (resolved.window_start, resolved.window_end) == (18 * 60, 22 * 60)


@pytest.mark.parametrize("phrase,offset,start_hour", [
    ("Today evening", 0, 17), ("Tomorrow morning", 1, 6), ("kal shaam", 1, 17),
    ("aaj raat", 0, 20), ("आज संध्याकाळी", 0, 17), ("उद्या सकाळी", 1, 6),
])
def test_multilingual_time_windows_are_deterministic(phrase, offset, start_hour):
    from zoneinfo import ZoneInfo
    now = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
    pref = resolve_time_preference(phrase, now=now, family_timezone=ZoneInfo("Asia/Kolkata"))
    assert pref.day == (now.astimezone(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=offset))
    assert pref.window_start == start_hour * 60
    assert not pref.ambiguous


def test_exact_preferred_time_is_returned_when_inside_overlap(agent_db):
    sessions, ids = agent_db
    from zoneinfo import ZoneInfo
    with sessions() as db:
        actor = db.get(models.Member, ids["actor"])
        desired = ids["start"] + timedelta(minutes=20)
        local = desired.astimezone(ZoneInfo("Asia/Kolkata"))
        result = FamilyToolbox(db, actor=actor).find_common_availability(
            CommonAvailabilityArgs(target_name="Ravi", preferred_time=local.strftime("%Y-%m-%d %H:%M")),
        )
    assert result["slots"]
    assert datetime.fromisoformat(result["slots"][0]["starts_at"]).astimezone(timezone.utc) == desired.astimezone(timezone.utc)
