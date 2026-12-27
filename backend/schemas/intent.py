from datetime import date, time
from enum import Enum
from pydantic import BaseModel, Field, field_validator


class Intent(str, Enum):
    SHARE_UPDATE = "share_update"
    REQUEST_CALL = "request_call"
    UPDATE_AVAILABILITY = "update_availability"
    REQUEST_BRIEFING = "request_briefing"
    ASK_FAMILY_INFO = "ask_family_info"
    UNKNOWN = "unknown"


class FamilyEvent(BaseModel):
    person: str | None = None
    description: str
    time_reference: str | None = None


class CallRequest(BaseModel):
    target: str | None = None
    preferred_time: str | None = None


class AvailabilityUpdate(BaseModel):
    time_reference: str = ""
    start_date: date | None = None
    start_time: time | None = None
    end_time: time | None = None
    recurrence_weekdays: list[int] | None = None
    all_day: bool = False


class IntentResult(BaseModel):

    intents: list[Intent] = Field(min_length=1)

    events: list[FamilyEvent] = Field(default_factory=list)

    call_requests: list[CallRequest] = Field(
        default_factory=list
    )

    availability: list[AvailabilityUpdate] = Field(
        default_factory=list
    )

    @field_validator("intents", mode="before")
    @classmethod
    def normalize_intents(cls, value):

        if value == []:
            return ["unknown"]

        return value
