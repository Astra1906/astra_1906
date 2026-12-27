import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from backend.api.dependencies import get_intent_service
from backend.schemas.intent import IntentResult
from backend.services.intent_service import IntentService
from backend.api.family import member_dep
from backend.models import Member

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["intent"])


class IntentRequest(BaseModel):
    message: str = Field(min_length=1, max_length=10000)


@router.post("/intent", response_model=IntentResult)
async def extract_intent(
    request: IntentRequest,
    actor: Member = Depends(member_dep),
    service: IntentService = Depends(get_intent_service),
) -> IntentResult:
    try:
        return await run_in_threadpool(service.extract, request.message)
    except Exception as exc:
        logger.exception("Intent extraction failed")
        raise HTTPException(status_code=502, detail="Intent service is temporarily unavailable") from exc
