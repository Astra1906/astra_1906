import logging
import threading

from sqlalchemy import select, text

from backend.agent.proactive import ProactiveService
from backend.config import PROACTIVE_EVALUATION_INTERVAL_SECONDS
from backend.db import SessionLocal, engine
from backend.models import FamilyCircle

logger = logging.getLogger(__name__)
from backend.observability import log_failure
ADVISORY_LOCK_ID = 1_195_922_225


def evaluate_all_families(stop_event: threading.Event | None = None) -> None:
    should_stop = lambda: stop_event is not None and stop_event.is_set()
    with SessionLocal() as db:
        family_ids = db.scalars(select(FamilyCircle.id)).all()
        for family_id in family_ids:
            if should_stop():
                return
            try:
                logger.info("Proactive evaluation result: %s", ProactiveService(db, should_stop=should_stop).evaluate_family(family_id))
            except Exception:
                db.rollback()
                log_failure(logger, "Scheduled proactive evaluation failed for a family")


class ProactiveRunner:
    """Dedicated single-process loop guarded by a PostgreSQL session advisory lock."""

    def __init__(self, *, interval_seconds: int = PROACTIVE_EVALUATION_INTERVAL_SECONDS, callback=evaluate_all_families):
        if interval_seconds < 60:
            raise ValueError("Scheduler interval must be at least 60 seconds")
        self.interval_seconds = interval_seconds
        self.callback = callback
        self.stop_event = threading.Event()
        self.connection = None

    def acquire_lock(self) -> None:
        self.connection = engine.connect()
        try:
            acquired = self.connection.execute(text("SELECT pg_try_advisory_lock(:lock_id)"), {"lock_id": ADVISORY_LOCK_ID}).scalar_one()
            if not acquired:
                raise RuntimeError("Another proactive scheduler already holds the PostgreSQL advisory lock")
            self.connection.commit()
        except Exception:
            self.connection.close()
            self.connection = None
            raise

    def run_forever(self) -> None:
        self.acquire_lock()
        logger.info("Proactive runner started; interval=%s seconds", self.interval_seconds)
        try:
            while not self.stop_event.wait(self.interval_seconds):
                self.run_cycle()
        finally:
            self.close()

    def stop(self) -> None:
        self.stop_event.set()

    def run_cycle(self) -> bool:
        try:
            if self.callback is evaluate_all_families:
                self.callback(self.stop_event)
            else:
                self.callback()
            return True
        except Exception:
            log_failure(logger, "Proactive runner cycle failed; it will retry next cycle")
            return False

    def close(self) -> None:
        if self.connection is not None:
            try:
                self.connection.execute(text("SELECT pg_advisory_unlock(:lock_id)"), {"lock_id": ADVISORY_LOCK_ID})
                self.connection.commit()
            finally:
                self.connection.close()
                self.connection = None
