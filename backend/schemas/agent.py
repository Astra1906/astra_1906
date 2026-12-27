import uuid
from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class AgentInteractionRequest(BaseModel):
    message: str = Field(min_length=1, max_length=10000)


class AgentInteractionResponse(BaseModel):
    response_text: str
    intents: dict | None
    pending_action: dict | None = None
    schedule_draft: dict | None = None
    commitment_draft: dict | None = None
    commitment_items: list[dict] = Field(default_factory=list)
    completion_candidates: list[dict] = Field(default_factory=list)
    classification: dict | None = None
    trace: list[dict]


class ActionDecision(BaseModel):
    approved: bool


class ProposalResponse(str, Enum):
    ACCEPT = "accept"
    DECLINE = "decline"
    REQUEST_RESCHEDULE = "request_reschedule"


class ProposalResponseRequest(BaseModel):
    response: ProposalResponse


class PendingActionOut(BaseModel):
    id: uuid.UUID
    status: str
    expires_at: datetime


class CallProposalOut(BaseModel):
    id: uuid.UUID
    requester_id: uuid.UUID
    target_id: uuid.UUID
    reschedule_of_id: uuid.UUID | None = None
    proposed_at: datetime | None
    duration_minutes: int = 15
    status: str
    created_at: datetime


class NotificationOut(BaseModel):
    id: uuid.UUID
    content: str
    status: str
    created_at: datetime


class AgentVoiceResponse(AgentInteractionResponse):
    transcript: str
    response_audio_base64: str
    response_audio_mime_type: str = "audio/wav"
