import uuid
from datetime import date, datetime, time
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class PreferencesConfirm(BaseModel):
    timezone: str = Field(min_length=1, max_length=64)
    preferred_call_start: time = time(8, 0)
    preferred_call_end: time = time(22, 0)
    availability_enabled: bool = True


class PreferenceOut(BaseModel):
    mode: str
    timezone: str
    preferred_call_start: time
    preferred_call_end: time
    availability_enabled: bool = True
    confirmed_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class BusyIntervalInput(BaseModel):
    starts_at_local: datetime
    ends_at_local: datetime
    timezone: str = Field(min_length=1, max_length=64)
    recurrence_weekdays: list[int] | None = None
    recurrence_until: date | None = None
    all_day: bool = False

    @field_validator("starts_at_local", "ends_at_local")
    @classmethod
    def local_datetime_only(cls, value: datetime):
        if value.tzinfo is not None and value.utcoffset() is not None:
            raise ValueError("Use local wall times without an offset and provide timezone separately")
        return value

    @field_validator("recurrence_weekdays")
    @classmethod
    def weekdays(cls, value):
        if value is not None and (not value or len(set(value)) != len(value) or any(day < 0 or day > 6 for day in value)):
            raise ValueError("recurrence_weekdays must contain unique weekdays from 0 to 6")
        return value

    @model_validator(mode="after")
    def order(self):
        if self.ends_at_local <= self.starts_at_local and self.ends_at_local.time() > self.starts_at_local.time():
            raise ValueError("ends_at_local must be after starts_at_local")
        return self


class BusyIntervalOut(BaseModel):
    id: uuid.UUID
    starts_at: datetime
    ends_at: datetime
    timezone: str
    recurrence_weekdays: list[int] | None
    recurrence_until: date | None
    all_day: bool

    model_config = ConfigDict(from_attributes=True)


class ScheduleDay(BaseModel):
    date: date
    busy: list[dict]
    potential_free: list[dict]


class WeekOut(BaseModel):
    mode: str
    timezone: str
    preferred_call_start: time
    preferred_call_end: time
    days: list[ScheduleDay]


class InterpretInput(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
