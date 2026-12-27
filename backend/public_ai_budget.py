"""Atomic persistent daily AI request reservations shared by public users."""
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from backend.config import PUBLIC_DAILY_AI_REQUEST_BUDGET
from backend.models import PublicAIDailyBudget


def reserve_public_ai_requests(db: Session, units: int = 1) -> bool:
    """Reserve provider-request units atomically; never reset per user/session."""
    if units < 1 or units > PUBLIC_DAILY_AI_REQUEST_BUDGET:
        return False
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        insert = pg_insert
    elif dialect == "sqlite":
        insert = sqlite_insert
    else:
        raise RuntimeError("Persistent AI budget requires PostgreSQL or SQLite")

    statement = insert(PublicAIDailyBudget).values(
        day=datetime.now(timezone.utc).date(), reserved_requests=units,
    ).on_conflict_do_update(
        index_elements=[PublicAIDailyBudget.day],
        set_={"reserved_requests": PublicAIDailyBudget.reserved_requests + units},
        where=PublicAIDailyBudget.reserved_requests + units <= PUBLIC_DAILY_AI_REQUEST_BUDGET,
    ).returning(PublicAIDailyBudget.reserved_requests)
    reserved = db.execute(statement).scalar_one_or_none()
    db.commit()
    return reserved is not None


def require_public_ai_requests(db: Session, units: int = 1) -> None:
    if not reserve_public_ai_requests(db, units):
        now = datetime.now(timezone.utc)
        reset_at = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
        raise HTTPException(
            status_code=429,
            detail="Dor's shared daily AI request allowance has been reached. Please try again tomorrow.",
            headers={"Retry-After": str(max(1, int((reset_at - now).total_seconds())))},
        )
