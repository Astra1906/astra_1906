import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ReadModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CircleOut(ReadModel):
    id: uuid.UUID
    name: str
    created_at: datetime


class DemoFamilyCreate(BaseModel):
    family_name: str = Field(min_length=1, max_length=120)
    member_name: str = Field(min_length=1, max_length=120)
    timezone: str | None = Field(default=None, max_length=64)


class MemberCreate(BaseModel):
    display_name: str = Field(min_length=1, max_length=120)
    timezone: str | None = Field(default=None, max_length=64)


class MemberOut(ReadModel):
    id: uuid.UUID
    family_id: uuid.UUID
    display_name: str
    role: str
    active: bool


class UpdateConfirmation(BaseModel):
    content: str = Field(min_length=1, max_length=5000)


class UpdateOut(ReadModel):
    id: uuid.UUID
    family_id: uuid.UUID
    author_id: uuid.UUID
    content: str
    status: str
    created_at: datetime


class EventOut(ReadModel):
    id: uuid.UUID
    family_id: uuid.UUID
    source_update_id: uuid.UUID | None
    title: str
    starts_at: datetime
    ends_at: datetime | None


class AvailabilityConfirmation(BaseModel):
    starts_at: datetime
    ends_at: datetime

    @field_validator("starts_at", "ends_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Datetime must include a timezone")
        return value

    @model_validator(mode="after")
    def validate_order(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        return self


class AvailabilityOut(ReadModel):
    id: uuid.UUID
    family_id: uuid.UUID
    member_id: uuid.UUID
    starts_at: datetime
    ends_at: datetime
    confirmed: bool
