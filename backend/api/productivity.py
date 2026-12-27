import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.agent.briefing import BriefingService
from backend.agent.proactive import ProactiveService
from backend.api.family import member_dep
from backend.db import get_db
from backend.models import Member, MemberRole, NotificationPreference, ProactiveSuggestion, SuggestionStatus
from backend.schemas.productivity import BriefingRequest, BriefingResult, NotificationPreferenceInput, NotificationPreferenceOut, SuggestionOut
from backend.public_ai_budget import require_public_ai_requests
from backend.observability import log_failure

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["briefings and proactive suggestions"])


@router.get("/briefings", response_model=BriefingResult)
def get_briefing(language_code: str = Query("hi-IN"), actor: Member = Depends(member_dep), db: Session = Depends(get_db)):
    require_public_ai_requests(db, 2)
    try:
        return BriefingService(db, actor).generate(language_code=language_code)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Unsupported briefing language") from exc
    except Exception as exc:
        log_failure(logger, "Briefing generation failed")
        raise HTTPException(status_code=502, detail="Briefing service is temporarily unavailable") from exc


@router.post("/briefings/audio", response_model=BriefingResult)
def get_audio_briefing(payload: BriefingRequest, actor: Member = Depends(member_dep), db: Session = Depends(get_db)):
    require_public_ai_requests(db, 3)
    try:
        return BriefingService(db, actor).generate(language_code=payload.language_code, include_audio=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Unsupported briefing language") from exc
    except Exception as exc:
        log_failure(logger, "Audio briefing generation failed")
        raise HTTPException(status_code=502, detail="Audio briefing service is temporarily unavailable") from exc


@router.get("/proactive/suggestions", response_model=list[SuggestionOut])
def list_suggestions(actor: Member = Depends(member_dep), db: Session = Depends(get_db)):
    return db.scalars(select(ProactiveSuggestion).where(
        ProactiveSuggestion.family_id == actor.family_id,
        ProactiveSuggestion.member_id == actor.id,
        ProactiveSuggestion.status == SuggestionStatus.PENDING,
        (ProactiveSuggestion.expires_at.is_(None)) | (ProactiveSuggestion.expires_at > datetime.now(timezone.utc)),
    ).order_by(ProactiveSuggestion.created_at.desc())).all()


@router.post("/proactive/suggestions/{suggestion_id}/dismiss", response_model=SuggestionOut)
def dismiss_suggestion(suggestion_id: uuid.UUID, actor: Member = Depends(member_dep), db: Session = Depends(get_db)):
    suggestion = db.scalar(select(ProactiveSuggestion).where(
        ProactiveSuggestion.id == suggestion_id,
        ProactiveSuggestion.family_id == actor.family_id,
        ProactiveSuggestion.member_id == actor.id,
    ).with_for_update())
    if suggestion is None:
        raise HTTPException(status_code=404, detail="Suggestion was not found")
    if suggestion.status != SuggestionStatus.PENDING:
        raise HTTPException(status_code=409, detail="Suggestion is no longer pending")
    suggestion.status = SuggestionStatus.DISMISSED
    db.commit()
    db.refresh(suggestion)
    return suggestion


@router.get("/notifications/preferences", response_model=NotificationPreferenceOut)
def get_notification_preferences(actor: Member = Depends(member_dep), db: Session = Depends(get_db)):
    preference = db.scalar(select(NotificationPreference).where(NotificationPreference.family_id == actor.family_id, NotificationPreference.member_id == actor.id))
    if preference is None:
        from datetime import time
        return NotificationPreferenceOut(member_id=actor.id, proactive_enabled=True, quiet_start=time(21), quiet_end=time(8), cooldown_hours=24, timezone="Asia/Kolkata")
    return NotificationPreferenceOut.model_validate(preference, from_attributes=True)


@router.put("/notifications/preferences", response_model=NotificationPreferenceOut)
def update_notification_preferences(payload: NotificationPreferenceInput, actor: Member = Depends(member_dep), db: Session = Depends(get_db)):
    preference = db.scalar(select(NotificationPreference).where(NotificationPreference.family_id == actor.family_id, NotificationPreference.member_id == actor.id))
    if preference is None:
        preference = NotificationPreference(family_id=actor.family_id, member_id=actor.id)
        db.add(preference)
    preference.proactive_enabled = payload.proactive_enabled
    preference.quiet_start = payload.quiet_start
    preference.quiet_end = payload.quiet_end
    preference.cooldown_hours = payload.cooldown_hours
    preference.timezone = payload.timezone
    db.commit()
    db.refresh(preference)
    return preference


@router.post("/agent/proactive/evaluate")
def evaluate_proactive(actor: Member = Depends(member_dep), db: Session = Depends(get_db)):
    if actor.role != MemberRole.ADMIN:
        raise HTTPException(status_code=403, detail="Only a family admin can run a local demo evaluation")
    try:
        return ProactiveService(db).evaluate_family(actor.family_id)
    except Exception as exc:
        log_failure(logger, "Manual proactive evaluation failed")
        raise HTTPException(status_code=502, detail="Proactive evaluation is temporarily unavailable") from exc
