import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from backend.api.dependencies import get_intent_service
from backend.schemas.intent import IntentResult
from backend.services.intent_service import IntentService
from backend.api.family import member_dep
from backend.models import Member
from backend.db import get_db
from backend.public_ai_budget import require_public_ai_requests
from sqlalchemy.orm import Session
from backend.observability import log_failure

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["intent"])


class IntentRequest(BaseModel):
    message: str = Field(min_length=1, max_length=10000)


@router.post("/intent", response_model=IntentResult)
async def extract_intent(
    request: IntentRequest,
    actor: Member = Depends(member_dep),
    service: IntentService = Depends(get_intent_service),
    db: Session = Depends(get_db),
) -> IntentResult:
    require_public_ai_requests(db, 1)
    try:
        return await run_in_threadpool(service.extract, request.message)
    except Exception as exc:
        log_failure(logger, "Intent extraction failed")
        raise HTTPException(status_code=502, detail="Intent service is temporarily unavailable") from exc
