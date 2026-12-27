from datetime import datetime, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
import pytest
from fastapi import HTTPException

from backend.db import Base
from backend.models import PublicAIDailyBudget
from backend.public_ai_budget import reserve_public_ai_requests


def test_public_ai_budget_is_persistent_and_shared_across_sessions(monkeypatch):
    import backend.public_ai_budget as budget

    monkeypatch.setattr(budget, "PUBLIC_DAILY_AI_REQUEST_BUDGET", 10)
    engine = create_engine("sqlite+pysqlite://")
    Base.metadata.create_all(engine)
    try:
        # These separate DB sessions represent unrelated demo personas/tokens.
        with Session(engine) as first_session:
            assert reserve_public_ai_requests(first_session, 6)
        with Session(engine) as second_session:
            assert not reserve_public_ai_requests(second_session, 5)
            assert reserve_public_ai_requests(second_session, 4)
        with Session(engine) as read_session:
            row = read_session.scalar(select(PublicAIDailyBudget))
            assert row is not None and row.reserved_requests == 10
            assert row.day == datetime.now(timezone.utc).date()
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_budget_rejects_invalid_or_oversized_reservations(monkeypatch):
    import backend.public_ai_budget as budget

    monkeypatch.setattr(budget, "PUBLIC_DAILY_AI_REQUEST_BUDGET", 5)
    engine = create_engine("sqlite+pysqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            assert not reserve_public_ai_requests(db, 0)
            assert not reserve_public_ai_requests(db, 6)
            assert db.scalar(select(PublicAIDailyBudget)) is None
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_shared_budget_exhaustion_returns_rate_limit(monkeypatch):
    import backend.public_ai_budget as budget

    monkeypatch.setattr(budget, "PUBLIC_DAILY_AI_REQUEST_BUDGET", 2)
    engine = create_engine("sqlite+pysqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            assert budget.reserve_public_ai_requests(db, 2)
            with pytest.raises(HTTPException) as error:
                budget.require_public_ai_requests(db, 1)
            assert error.value.status_code == 429
            assert int(error.value.headers["Retry-After"]) > 0
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
