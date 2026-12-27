import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized.count("@") != 1 or any(ch.isspace() for ch in normalized):
            raise ValueError("Enter a valid email address")
        local, domain = normalized.split("@")
        if not local or "." not in domain or domain.startswith(".") or domain.endswith("."):
            raise ValueError("Enter a valid email address")
        return normalized


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user_id: uuid.UUID


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    member_id: uuid.UUID | None

    model_config = ConfigDict(from_attributes=True)


class FamilyCreateRequest(BaseModel):
    family_name: str = Field(min_length=1, max_length=120)
    display_name: str = Field(min_length=1, max_length=120)
    timezone: str | None = Field(default=None, max_length=64)


class InvitationCreateRequest(BaseModel):
    expires_in_hours: int = Field(default=168, ge=1, le=720)
    max_uses: int = Field(default=1, ge=1, le=20)


class InvitationOut(BaseModel):
    code: str
    expires_at: datetime
    max_uses: int


class InvitationRedeemRequest(BaseModel):
    code: str = Field(min_length=32, max_length=100)
    display_name: str = Field(min_length=1, max_length=120)
    timezone: str | None = Field(default=None, max_length=64)


class DemoSessionCreate(BaseModel):
    timezone: str | None = Field(default=None, max_length=64)


class DemoSessionOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    family_id: uuid.UUID
    current_member_id: uuid.UUID
    members: list[dict]


class DemoSessionStateOut(BaseModel):
    expires_at: datetime
    family_id: uuid.UUID
    current_member_id: uuid.UUID
    members: list[dict]


class DemoPersonaSwitch(BaseModel):
    member_id: uuid.UUID
