import uuid
from datetime import datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator


class NotificationPreferenceInput(BaseModel):
    proactive_enabled: bool = True
    quiet_start: time = time(21, 0)
    quiet_end: time = time(8, 0)
    cooldown_hours: int = Field(default=24, ge=0, le=720)
    timezone: str = "Asia/Kolkata"

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Unknown timezone") from exc
        return value


class NotificationPreferenceOut(NotificationPreferenceInput):
    model_config = ConfigDict(from_attributes=True)
    member_id: uuid.UUID


class SuggestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    target_id: uuid.UUID | None
    trigger: str
    title: str
    message: str
    source_update_id: uuid.UUID | None
    source_event_id: uuid.UUID | None
    source_call_proposal_id: uuid.UUID | None
    proposed_at: datetime | None
    status: str
    created_at: datetime


class BriefingRequest(BaseModel):
    language_code: str = "hi-IN"


class BriefingReference(BaseModel):
    source_type: str
    source_id: uuid.UUID
    label: str


class BriefingLine(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    source_ids: list[uuid.UUID] = Field(min_length=1)


class BriefingResult(BaseModel):
    member_id: uuid.UUID
    language_code: str
    lines: list[BriefingLine]
    conversation_starters: list[BriefingLine]
    references: list[BriefingReference]
    audio_base64: str | None = None
    audio_mime_type: str | None = None
