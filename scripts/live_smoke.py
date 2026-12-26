"""Explicit paid live smoke test against a running local app and PostgreSQL.

Never run from pytest. Set GHARCONNECT_RUN_LIVE_SMOKE=1 to opt in.
"""
import argparse
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, text

from backend.db import SessionLocal, engine
from backend.models import AvailabilitySlot, CallProposal, FamilyCircle, FamilyEvent, FamilyUpdate, LanguageVerification, Member, Notification, NotificationPreference, PendingAgentAction, ProactiveSuggestion, Reminder

EXPECTED_MIGRATION = "0004_language_verifications"


def record_live_components(code: str, *, llm: bool = False, stt: bool = False, tts: bool = False) -> None:
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        row = db.get(LanguageVerification, code)
        if row is None:
            row = LanguageVerification(language_code=code)
            db.add(row)
        if llm:
            row.llm_tested_at = now
        if stt:
            row.stt_tested_at = now
        if tts:
            row.tts_tested_at = now


def run(base_url: str, audio_path: Path | None = None, language_code: str = "hi-IN") -> None:
    family_id = None
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            migration = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        if migration != EXPECTED_MIGRATION:
            raise RuntimeError(f"Database migration is {migration}; expected {EXPECTED_MIGRATION}")
        print(f"PASS PostgreSQL connected; migration={migration}")

        with httpx.Client(base_url=base_url.rstrip("/"), timeout=180.0) as client:
            health = client.get("/health")
            health.raise_for_status()
            family_response = client.post("/api/v1/family/demo", json={"family_name": f"Live smoke {uuid.uuid4().hex[:8]}", "member_name": "Live Asha"})
            family_response.raise_for_status()
            family_id = uuid.UUID(family_response.json()["family"]["id"])
            actor_id = family_response.json()["member"]["id"]
            actor_headers = {"X-Demo-Member-ID": actor_id}
            target_response = client.post("/api/v1/family/members", headers=actor_headers, json={"display_name": "Live Ravi"})
            target_response.raise_for_status()
            target_id = target_response.json()["id"]
            target_headers = {"X-Demo-Member-ID": target_id}

            update = client.post("/api/v1/family/updates/confirm", headers=target_headers, json={"content": "Live Ravi planted a basil seedling this week."})
            update.raise_for_status()
            # Round to a minute so the exact preference is inside the synthetic
            # one-hour overlap and is representable by the scheduling parser.
            start = (datetime.now(timezone.utc) + timedelta(days=2)).replace(second=0, microsecond=0)
            for member_headers in (actor_headers, target_headers):
                response = client.post("/api/v1/family/availability/confirm", headers=member_headers, json={"starts_at": start.isoformat(), "ends_at": (start + timedelta(hours=1)).isoformat()})
                response.raise_for_status()
                availability = client.get("/api/v1/family/availability", headers=member_headers)
                availability.raise_for_status()
                if not availability.json():
                    raise RuntimeError("Confirmed availability was not returned for a synthetic demo member")
            print("PASS isolated synthetic family and shared availability created")

            preferred_at = (start + timedelta(minutes=15)).astimezone(ZoneInfo("Asia/Kolkata"))
            request = f"Please help me arrange a family call with Live Ravi on {preferred_at:%Y-%m-%d} at {preferred_at:%H:%M}."
            interaction = client.post("/api/v1/agent/interactions", headers=actor_headers, json={"message": request})
            interaction.raise_for_status()
            interaction_result = interaction.json()
            pending = interaction_result.get("pending_action")
            if not pending:
                intents = interaction_result.get("intents") or {}
                calls = intents.get("call_requests") or []
                extracted_preference = calls[0].get("preferred_time") if calls else None
                raise RuntimeError(
                    "Agent did not prepare a call action for synthetic request "
                    f"{request!r}; extracted_preferred_time={extracted_preference!r}; "
                    f"response={interaction_result.get('response_text')!r}; "
                    f"trace={interaction_result.get('trace')!r}"
                )
            print(f"PASS synthetic call request={request!r}; extracted_preferred_time={(interaction_result.get('intents') or {}).get('call_requests', [{}])[0].get('preferred_time')!r}; scheduling=approval proposal prepared")
            approval = client.post(f"/api/v1/agent/actions/{pending['id']}/decision", headers=actor_headers, json={"approved": True})
            approval.raise_for_status()
            if approval.json().get("status") != "approved":
                raise RuntimeError("Approval did not persist a proposal")
            incoming = client.get("/api/v1/agent/call-proposals?direction=incoming", headers=target_headers)
            incoming.raise_for_status()
            proposal = next((item for item in incoming.json() if item["requester_id"] == actor_id), None)
            if proposal is None:
                raise RuntimeError("Recipient did not receive the call proposal")
            accepted = client.post(f"/api/v1/agent/call-proposals/{proposal['id']}/response", headers=target_headers, json={"response": "accept"})
            accepted.raise_for_status()
            if accepted.json()["status"] != "confirmed":
                raise RuntimeError("Recipient acceptance was not persisted")
            print("PASS real Sarvam intent extraction, call approval and recipient acceptance")

            read_question = "What update did Live Ravi share?"
            read = client.post("/api/v1/agent/interactions", headers=actor_headers, json={"message": read_question})
            read.raise_for_status()
            read_result = read.json()
            read_trace = read_result.get("trace", [])
            tool_step = next((step for step in read_trace if step.get("node") == "answer_family_query"), None)
            selection_mode = (tool_step or {}).get("detail", "")
            if not tool_step or tool_step.get("status") != "ok" or not any(mode in selection_mode for mode in ("selection_mode=native_function_call", "selection_mode=structured_json_fallback")):
                raise RuntimeError(
                    f"Agent did not complete a validated read-only tool selection for synthetic question {read_question!r}; "
                    f"extracted_intents={(read_result.get('intents') or {}).get('intents')!r}; "
                    f"route_and_tool_trace={read_trace!r}; response={read_result.get('response_text')!r}"
                )
            print(f"PASS synthetic family question={read_question!r}; extracted_intents={(read_result.get('intents') or {}).get('intents')!r}; selection_trace={read_trace!r}")
            record_live_components("en-IN", llm=True)
            print(f"PASS Sarvam read-only selection mode={'native_function_call' if 'native_function_call' in selection_mode else 'structured_json_fallback'}")

            if audio_path:
                with audio_path.open("rb") as audio:
                    voice = client.post("/api/v1/agent/interactions/voice", headers=actor_headers, data={"language_code": language_code}, files={"file": (audio_path.name, audio, "audio/wav" if audio_path.suffix.lower() == ".wav" else "application/octet-stream")})
                voice.raise_for_status()
                if not voice.json().get("response_audio_base64"):
                    raise RuntimeError("Voice agent did not return private response audio")
                record_live_components(language_code, llm=True, stt=True, tts=True)
                print(f"PASS live voice agent interaction ({language_code})")
            else:
                print("SKIP live voice test: no audio file supplied")
    finally:
        if family_id is not None:
            with SessionLocal.begin() as db:
                db.execute(delete(ProactiveSuggestion).where(ProactiveSuggestion.family_id == family_id))
                db.execute(delete(NotificationPreference).where(NotificationPreference.family_id == family_id))
                db.execute(delete(PendingAgentAction).where(PendingAgentAction.family_id == family_id))
                db.execute(delete(Notification).where(Notification.family_id == family_id))
                db.execute(delete(CallProposal).where(CallProposal.family_id == family_id))
                db.execute(delete(Reminder).where(Reminder.family_id == family_id))
                db.execute(delete(AvailabilitySlot).where(AvailabilitySlot.family_id == family_id))
                db.execute(delete(FamilyEvent).where(FamilyEvent.family_id == family_id))
                db.execute(delete(FamilyUpdate).where(FamilyUpdate.family_id == family_id))
                db.execute(delete(Member).where(Member.family_id == family_id))
                db.execute(delete(FamilyCircle).where(FamilyCircle.id == family_id))
            print(f"CLEANED synthetic family {family_id}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=os.getenv("GHARCONNECT_BASE_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--audio", type=Path, default=Path(os.environ["GHARCONNECT_SAMPLE_AUDIO"]) if os.getenv("GHARCONNECT_SAMPLE_AUDIO") else None)
    parser.add_argument("--language-code", default=os.getenv("GHARCONNECT_LIVE_LANGUAGE_CODE", "hi-IN"))
    args = parser.parse_args()
    if os.getenv("GHARCONNECT_RUN_LIVE_SMOKE") != "1":
        print("Refusing to call paid APIs. Set GHARCONNECT_RUN_LIVE_SMOKE=1 to opt in.", file=sys.stderr)
        return 2
    if args.audio is not None and not args.audio.is_file():
        parser.error("--audio does not name a readable local sample file")
    try:
        run(args.base_url, args.audio, args.language_code)
    except Exception as exc:
        print(f"LIVE SMOKE FAILED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
