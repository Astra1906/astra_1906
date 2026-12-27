import json
import uuid
import base64
from datetime import datetime, timedelta, timezone, time

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend import models
from backend.agent.briefing import BriefingService
from backend.agent.proactive import ProactiveService, is_quiet_now
from backend.agent.scheduler import ProactiveRunner
from backend.db import Base
from backend.db import get_db
from backend.api import family as family_api
from backend.api import productivity as productivity_api
from backend.main import app


class FakeLLM:
    def __init__(self):
        self.calls = []
    def generate(self, user_message, system_prompt):
        self.calls.append((user_message, system_prompt))
        if "Create a short personalised" in system_prompt:
            payload = json.loads(user_message)
            source_id = payload["sources"][0]["id"]
            bad_id = str(uuid.uuid4())
            return json.dumps({
                "lines": [{"text": "A grounded family fact.", "source_ids": [source_id]}, {"text": "Unsupported citation.", "source_ids": [bad_id]}],
                "conversation_starters": [{"text": "Ask about this update?", "source_ids": [source_id]}],
            })
        return "You could ask about the upcoming family event."


@pytest.fixture
def productivity_db():
    engine = create_engine("sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    # Stable daytime in the configured Asia/Kolkata zone, outside quiet hours.
    now = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
    with sessions() as db:
        family = models.FamilyCircle(name="Productivity family")
        other = models.FamilyCircle(name="Other family")
        db.add_all([family, other])
        db.flush()
        member = models.Member(family_id=family.id, display_name="Asha", role=models.MemberRole.ADMIN)
        relative = models.Member(family_id=family.id, display_name="Ravi")
        outsider = models.Member(family_id=other.id, display_name="Mira", role=models.MemberRole.ADMIN)
        db.add_all([member, relative, outsider])
        db.flush()
        update = models.FamilyUpdate(family_id=family.id, author_id=relative.id, content="Ravi planted marigolds.", status=models.UpdateStatus.APPROVED)
        event = models.FamilyEvent(family_id=family.id, title="Mira's music recital", starts_at=now + timedelta(days=2))
        db.add_all([update, event])
        db.commit()
        ids = {"family": family.id, "other": other.id, "member": member.id, "relative": relative.id, "outsider": outsider.id, "update": update.id, "event": event.id}
    try:
        yield sessions, ids, now
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_proactive_eligibility_creates_source_referenced_suggestion(productivity_db):
    sessions, ids, now = productivity_db
    llm = FakeLLM()
    with sessions() as db:
        result = ProactiveService(db, llm_service=llm, now=now).evaluate_family(ids["family"])
        suggestions = db.scalars(select(models.ProactiveSuggestion).where(models.ProactiveSuggestion.member_id == ids["member"])).all()
        assert result["created"] > 0
        assert suggestions
        assert suggestions[0].source_event_id == ids["event"] or suggestions[0].source_update_id == ids["update"]
        assert db.scalar(select(func.count()).select_from(models.CallProposal)) == 0


def test_duplicate_suggestion_prevention_includes_dismissals(productivity_db):
    sessions, ids, now = productivity_db
    with sessions() as db:
        db.add(models.NotificationPreference(family_id=ids["family"], member_id=ids["member"], proactive_enabled=True, quiet_start=time(22), quiet_end=time(6), cooldown_hours=0, timezone="UTC"))
        db.commit()
        first = ProactiveService(db, llm_service=FakeLLM(), now=now).evaluate_family(ids["family"])
        row = db.scalar(select(models.ProactiveSuggestion).where(models.ProactiveSuggestion.member_id == ids["member"]))
        row.status = models.SuggestionStatus.DISMISSED
        db.commit()
        second = ProactiveService(db, llm_service=FakeLLM(), now=now + timedelta(days=2),).evaluate_family(ids["family"])
        assert first["created"] > 0
        assert second["skipped_duplicate"] > 0


@pytest.mark.parametrize("quiet,enabled", [(True, True), (False, False)])
def test_proactive_respects_quiet_hours_and_preferences(productivity_db, quiet, enabled):
    sessions, ids, _ = productivity_db
    now = datetime(2026, 12, 26, 20, 0, tzinfo=timezone.utc)  # 01:30 in Asia/Kolkata
    with sessions() as db:
        db.add(models.NotificationPreference(
            family_id=ids["family"], member_id=ids["member"], proactive_enabled=enabled,
            quiet_start=time(22), quiet_end=time(6), cooldown_hours=0, timezone="Asia/Kolkata",
        ))
        db.commit()
        llm = FakeLLM()
        result = ProactiveService(db, llm_service=llm, now=now).evaluate_family(ids["family"])
        assert result["created"] == 0
        assert not llm.calls
        assert result["skipped_quiet_hours"] > 0 if quiet else result["skipped_preference"] > 0


def test_cooldown_prevents_second_evaluation(productivity_db):
    sessions, ids, now = productivity_db
    with sessions() as db:
        service = ProactiveService(db, llm_service=FakeLLM(), now=now)
        first = service.evaluate_family(ids["family"])
        second = ProactiveService(db, llm_service=FakeLLM(), now=now + timedelta(minutes=10)).evaluate_family(ids["family"])
        assert first["created"] > 0
        assert second["skipped_cooldown"] > 0


def test_proactive_evaluation_is_family_scoped(productivity_db):
    sessions, ids, now = productivity_db
    with sessions() as db:
        result = ProactiveService(db, llm_service=FakeLLM(), now=now).evaluate_family(ids["family"])
        rows = db.scalars(select(models.ProactiveSuggestion)).all()
        assert result["members_checked"] == 2
        assert rows and all(row.family_id == ids["family"] for row in rows)
        assert db.scalar(select(func.count()).select_from(models.ProactiveSuggestion).where(models.ProactiveSuggestion.member_id == ids["outsider"])) == 0


def test_briefing_citations_must_reference_authorised_family_sources(productivity_db):
    sessions, ids, now = productivity_db
    with sessions() as db:
        actor = db.get(models.Member, ids["member"])
        llm = FakeLLM()
        briefing = BriefingService(db, actor, llm_service=llm, now=now).generate()
        source_ids = {str(reference.source_id) for reference in briefing.references}
        assert len(briefing.lines) == 1
        assert set(map(str, briefing.lines[0].source_ids)) <= source_ids
        assert all(set(map(str, line.source_ids)) <= source_ids for line in briefing.conversation_starters)


def test_audio_briefing_returns_base64_and_removes_output(productivity_db):
    sessions, ids, now = productivity_db
    class FakeTTS:
        output_path = None
        def synthesize(self, text, output_path, language_code, speaker):
            from pathlib import Path
            self.output_path = output_path
            Path(output_path).write_bytes(b"briefing-wav")
    with sessions() as db:
        actor = db.get(models.Member, ids["member"])
        tts = FakeTTS()
        result = BriefingService(db, actor, llm_service=FakeLLM(), tts_service=tts, now=now).generate(include_audio=True)
        from pathlib import Path
        assert base64.b64decode(result.audio_base64) == b"briefing-wav"
        assert not Path(tts.output_path).exists()


def test_preference_endpoints_and_suggestion_dismissal_are_member_scoped(monkeypatch, productivity_db):
    sessions, ids, _ = productivity_db
    def override_db():
        with sessions() as db:
            yield db
    app.dependency_overrides[get_db] = override_db
    monkeypatch.setattr(family_api, "DEMO_IDENTITY_ENABLED", True)
    try:
        with sessions() as db:
            suggestion = models.ProactiveSuggestion(
                family_id=ids["family"], member_id=ids["member"], trigger=models.SuggestionTrigger.UPCOMING_EVENT,
                dedupe_key="demo-dedupe", title="Event soon", message="Check in about the recital.",
                source_event_id=ids["event"], status=models.SuggestionStatus.PENDING,
            )
            db.add(suggestion)
            db.commit()
            suggestion_id = suggestion.id
        client = TestClient(app)
        headers = {"X-Demo-Member-ID": str(ids["member"])}
        preferences = client.put("/api/v1/notifications/preferences", headers=headers, json={"proactive_enabled": False, "quiet_start": "22:00:00", "quiet_end": "07:00:00", "cooldown_hours": 48, "timezone": "Asia/Kolkata"})
        assert preferences.status_code == 200
        assert preferences.json()["proactive_enabled"] is False
        listed = client.get("/api/v1/proactive/suggestions", headers=headers)
        assert listed.status_code == 200 and len(listed.json()) == 1
        outsider = client.post(f"/api/v1/proactive/suggestions/{suggestion_id}/dismiss", headers={"X-Demo-Member-ID": str(ids["outsider"])})
        assert outsider.status_code == 404
        dismissed = client.post(f"/api/v1/proactive/suggestions/{suggestion_id}/dismiss", headers=headers)
        assert dismissed.status_code == 200 and dismissed.json()["status"] == "dismissed"
    finally:
        app.dependency_overrides.clear()
        monkeypatch.setattr(family_api, "DEMO_IDENTITY_ENABLED", False)


def test_language_live_status_requires_all_components(productivity_db):
    sessions, _, _ = productivity_db
    def override_db():
        with sessions() as db:
            yield db
    app.dependency_overrides[get_db] = override_db
    try:
        with sessions() as db:
            db.add(models.LanguageVerification(language_code="mr-IN", llm_tested_at=datetime.now(timezone.utc)))
            db.commit()
        response = TestClient(app).get("/api/v1/languages")
        marathi = next(language for language in response.json()["languages"] if language["code"] == "mr-IN")
        assert marathi["tested_components"] == {"llm": True, "stt": False, "tts": False}
        assert not marathi["tested_live"]
        with sessions() as db:
            row = db.get(models.LanguageVerification, "mr-IN")
            row.stt_tested_at = datetime.now(timezone.utc)
            row.tts_tested_at = datetime.now(timezone.utc)
            db.commit()
        response = TestClient(app).get("/api/v1/languages")
        marathi = next(language for language in response.json()["languages"] if language["code"] == "mr-IN")
        assert marathi["tested_live"]
    finally:
        app.dependency_overrides.clear()


def test_manual_evaluation_requires_demo_admin(monkeypatch, productivity_db):
    sessions, ids, _ = productivity_db
    def override_db():
        with sessions() as db:
            yield db
    class FakeProactiveService:
        def __init__(self, _db):
            pass
        def evaluate_family(self, family_id):
            return {"family": str(family_id), "created": 2}
    app.dependency_overrides[get_db] = override_db
    monkeypatch.setattr(family_api, "DEMO_IDENTITY_ENABLED", True)
    monkeypatch.setattr(productivity_api, "ProactiveService", FakeProactiveService)
    try:
        client = TestClient(app)
        admin = client.post("/api/v1/agent/proactive/evaluate", headers={"X-Demo-Member-ID": str(ids["member"])})
        assert admin.status_code == 200 and admin.json()["created"] == 2
        member = client.post("/api/v1/agent/proactive/evaluate", headers={"X-Demo-Member-ID": str(ids["relative"])})
        assert member.status_code == 403
    finally:
        app.dependency_overrides.clear()
        monkeypatch.setattr(family_api, "DEMO_IDENTITY_ENABLED", False)


def test_notification_quiet_window_crosses_midnight():
    now = datetime(2026, 12, 26, 20, 0, tzinfo=timezone.utc)
    assert is_quiet_now(now, quiet_start=time(22), quiet_end=time(6), timezone_name="Asia/Kolkata")


def test_scheduler_catches_cycle_errors_and_continues():
    runner = ProactiveRunner(interval_seconds=60, callback=lambda: (_ for _ in ()).throw(RuntimeError("mock failure")))
    assert runner.run_cycle() is False


def test_proactive_never_creates_call_proposals_without_approval(productivity_db):
    sessions, ids, now = productivity_db
    with sessions() as db:
        ProactiveService(db, llm_service=FakeLLM(), now=now).evaluate_family(ids["family"])
        assert db.scalar(select(func.count()).select_from(models.CallProposal)) == 0


def test_proactive_suggestions_persist_two_per_member_daily_limit(productivity_db):
    sessions, ids, now = productivity_db
    with sessions() as db:
        for member_id in (ids["member"], ids["relative"]):
            db.add(models.NotificationPreference(family_id=ids["family"], member_id=member_id, proactive_enabled=True, quiet_start=time(22), quiet_end=time(6), cooldown_hours=0, timezone="UTC"))
        for index in range(4):
            db.add(models.FamilyEvent(family_id=ids["family"], title=f"Family event {index}", starts_at=now + timedelta(days=1, minutes=index)))
        db.commit()
        result = ProactiveService(db, llm_service=FakeLLM(), now=now, max_per_member_daily=2, ai_daily_budget=25).evaluate_family(ids["family"])
        for member_id in (ids["member"], ids["relative"]):
            reserved = db.get(models.MemberDailySuggestionBudget, (member_id, now.date()))
            assert reserved is not None and reserved.reserved_suggestions == 2
        assert result["created"] == 4
        second = ProactiveService(db, llm_service=FakeLLM(), now=now + timedelta(hours=1), max_per_member_daily=2, ai_daily_budget=25).evaluate_family(ids["family"])
        assert second["created"] == 0
        assert second["skipped_daily_member_limit"] > 0


def test_global_proactive_ai_budget_is_persistent_and_bounded(productivity_db):
    sessions, ids, now = productivity_db
    with sessions() as db:
        for member_id in (ids["member"], ids["relative"]):
            db.add(models.NotificationPreference(family_id=ids["family"], member_id=member_id, proactive_enabled=True, quiet_start=time(22), quiet_end=time(6), cooldown_hours=0, timezone="UTC"))
        extra = models.Member(family_id=ids["family"], display_name="Mira")
        db.add(extra)
        db.flush()
        db.add(models.FamilyUpdate(family_id=ids["family"], author_id=extra.id, content="Mira visited the garden.", status=models.UpdateStatus.APPROVED))
        db.commit()
        llm = FakeLLM()
        first = ProactiveService(db, llm_service=llm, now=now, max_per_member_daily=5, ai_daily_budget=1).evaluate_family(ids["family"])
        reservation = db.get(models.DailySchedulerBudget, now.date())
        assert reservation is not None and reservation.reserved_requests == 1
        assert len(llm.calls) == 1
        assert first["skipped_ai_budget"] >= 1
        second = ProactiveService(db, llm_service=FakeLLM(), now=now + timedelta(hours=1), max_per_member_daily=5, ai_daily_budget=1).evaluate_family(ids["family"])
        assert second["ai_requests_reserved"] == 0
        assert second["skipped_ai_budget"] >= 1


def test_event_relative_commitment_creates_deterministic_follow_up_opportunity(productivity_db):
    sessions, ids, now = productivity_db
    with sessions() as db:
        commitment = models.FamilyCommitment(
            family_id=ids["family"], owner_id=ids["member"], target_id=ids["relative"],
            description="Ask Ravi how the recital went", dedupe_key="event-aware-test",
            source_event_id=ids["event"], event_offset_minutes=0, status=models.CommitmentStatus.PENDING,
        )
        db.add(commitment)
        db.commit()
        service = ProactiveService(db, llm_service=FakeLLM(), now=now + timedelta(days=2, minutes=1))
        opportunities = service._opportunities(ids["family"], db.get(models.Member, ids["member"]))
        match = next(item for item in opportunities if item.source_commitment_id == commitment.id)
        assert match.trigger == models.SuggestionTrigger.COMMITMENT_DUE
        assert match.source_event_id == ids["event"]
        assert "recital" in match.facts["description"]


def test_proactive_evaluation_observes_shutdown_between_members(productivity_db):
    sessions, ids, now = productivity_db
    with sessions() as db:
        result = ProactiveService(db, llm_service=FakeLLM(), now=now, should_stop=lambda: True).evaluate_family(ids["family"])
        assert result["stopped"] == 1
        assert result["members_checked"] == 0
