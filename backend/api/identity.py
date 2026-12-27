import hashlib
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import DEMO_SESSIONS_ENABLED
from backend.models import DemoSession, Member, User
from backend.security import TokenError, decode_access_token


def bearer_value(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, _, value = authorization.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        raise HTTPException(status_code=401, detail="A valid bearer token is required", headers={"WWW-Authenticate": "Bearer"})
    return value.strip()


def find_demo_session(db: Session, token: str) -> DemoSession | None:
    if not DEMO_SESSIONS_ENABLED:
        return None
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    session = db.scalar(select(DemoSession).where(DemoSession.token_hash == digest))
    expiry = session.expires_at if session is not None else None
    if expiry is not None and (expiry.tzinfo is None or expiry.utcoffset() is None):
        expiry = expiry.replace(tzinfo=timezone.utc)
    if session is None or expiry <= datetime.now(timezone.utc):
        return None
    return session


def resolve_member(db: Session, token: str) -> Member:
    try:
        user_id = decode_access_token(token)
    except TokenError:
        demo_session = find_demo_session(db, token)
        if demo_session is None:
            raise HTTPException(status_code=401, detail="Access token is invalid or expired", headers={"WWW-Authenticate": "Bearer"})
        member = db.scalar(select(Member).where(Member.id == demo_session.current_member_id, Member.family_id == demo_session.family_id, Member.active.is_(True)))
        if member is None:
            raise HTTPException(status_code=401, detail="Demo session is no longer available", headers={"WWW-Authenticate": "Bearer"})
        return member

    user = db.get(User, user_id)
    if user is None or not user.active:
        raise HTTPException(status_code=401, detail="Access token is invalid or expired", headers={"WWW-Authenticate": "Bearer"})
    member = db.scalar(select(Member).where(Member.user_id == user.id, Member.active.is_(True)))
    if member is None:
        raise HTTPException(status_code=403, detail="Create or join a family before using family features")
    return member


def require_demo_session(db: Session, token: str) -> DemoSession:
    session = find_demo_session(db, token)
    if session is None:
        raise HTTPException(status_code=401, detail="Demo session is invalid or expired", headers={"WWW-Authenticate": "Bearer"})
    return session
