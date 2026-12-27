import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class CommitmentConfirm(BaseModel):
    description: str = Field(min_length=3, max_length=500)
    source_context: str | None = Field(default=None, max_length=200)
    target_name: str | None = Field(default=None, max_length=120)
    source_event_title: str | None = Field(default=None, max_length=200)
    source_update_id: uuid.UUID | None = None
    due_at: datetime | None = None
    event_offset_minutes: int | None = Field(default=None, ge=-525600, le=525600)

    @field_validator("due_at")
    @classmethod
    def aware_due(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("due_at must include a timezone offset")
        return value

    @model_validator(mode="after")
    def consistent_due(self):
        if self.due_at is not None and self.event_offset_minutes is not None:
            raise ValueError("Choose an absolute due time or an event-relative trigger, not both")
        if self.event_offset_minutes is not None and not self.source_event_title:
            raise ValueError("An event title is required for an event-relative trigger")
        return self


class RemindLater(BaseModel):
    due_at: datetime

    @field_validator("due_at")
    @classmethod
    def future_due(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("due_at must include a timezone offset")
        return value


class CommitmentOut(BaseModel):
    id: uuid.UUID
    owner_id: uuid.UUID
    owner_name: str
    target_id: uuid.UUID | None
    target_name: str | None
    description: str
    source_update_id: uuid.UUID | None
    source_event_id: uuid.UUID | None
    source_event_title: str | None
    source_context: str | None
    due_at: datetime | None
    event_offset_minutes: int | None
    status: str
    created_at: datetime
    completed_at: datetime | None
    is_due: bool
    is_overdue: bool

    model_config = ConfigDict(from_attributes=True)
