from datetime import date, datetime, time, timedelta, timezone
import uuid

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.availability import AvailabilityCalculator, merge, subtract
from backend.agent.approvals import _is_still_available
from backend.db import Base
from backend.models import AvailabilitySlot, BusyInterval, CallProposal, FamilyCircle, Member, MemberSchedulingPreference, PendingAgentAction, ProposalStatus, SchedulingMode


def test_merge_and_subtract_overlapping_busy_intervals():
    day = datetime(2026, 12, 28, tzinfo=timezone.utc)
    windows = [(day, day + timedelta(hours=10))]
    blocks = [(day + timedelta(hours=2), day + timedelta(hours=4)), (day + timedelta(hours=3), day + timedelta(hours=5))]
    assert merge(blocks) == [(day + timedelta(hours=2), day + timedelta(hours=5))]
    assert subtract(windows, blocks) == [(day, day + timedelta(hours=2)), (day + timedelta(hours=5), day + timedelta(hours=10))]


def test_weekly_recurring_busy_and_timezone_conversion():
    engine = create_engine("sqlite+pysqlite://")
    Base.metadata.create_all(engine)
    now = datetime(2026, 12, 27, 18, 30, tzinfo=timezone.utc)
    with Session(engine) as db:
        family = FamilyCircle(name="Synthetic")
        db.add(family); db.flush()
        person = Member(family_id=family.id, display_name="Asha")
        db.add(person); db.flush()
        db.add(MemberSchedulingPreference(member_id=person.id, family_id=family.id, mode=SchedulingMode.BUSY_TIME, timezone="Asia/Kolkata", preferred_call_start=time(8), preferred_call_end=time(22), confirmed_at=now))
        db.add(BusyInterval(family_id=family.id, member_id=person.id, timezone="Asia/Kolkata", starts_at=datetime(2026, 12, 28, 3, 30, tzinfo=timezone.utc), ends_at=datetime(2026, 12, 28, 10, 30, tzinfo=timezone.utc), recurrence_weekdays=[0, 1, 2, 3, 4], all_day=False))
        db.flush()
        free = AvailabilityCalculator(db, now=now, horizon_days=1).free_intervals(family.id, person.id)
        # Monday local 09:00–16:00 is blocked; default local calling window is 08:00–22:00.
        assert free[0] == (datetime(2026, 12, 28, 2, 30, tzinfo=timezone.utc), datetime(2026, 12, 28, 3, 30, tzinfo=timezone.utc))
        assert free[1] == (datetime(2026, 12, 28, 10, 30, tzinfo=timezone.utc), datetime(2026, 12, 28, 16, 30, tzinfo=timezone.utc))
    Base.metadata.drop_all(engine); engine.dispose()


def test_unconfigured_and_legacy_account_compatibility():
    engine = create_engine("sqlite+pysqlite://")
    Base.metadata.create_all(engine)
    now = datetime(2026, 12, 28, tzinfo=timezone.utc)
    with Session(engine) as db:
        family = FamilyCircle(name="Compatibility"); db.add(family); db.flush()
        fresh = Member(family_id=family.id, display_name="New"); old = Member(family_id=family.id, display_name="Old")
        db.add_all([fresh, old]); db.flush()
        db.add_all([
            MemberSchedulingPreference(member_id=fresh.id, family_id=family.id, mode=SchedulingMode.UNCONFIGURED, timezone="Asia/Kolkata"),
            AvailabilitySlot(family_id=family.id, member_id=old.id, starts_at=now + timedelta(hours=1), ends_at=now + timedelta(hours=3), confirmed=True),
        ])
        db.flush()
        calc = AvailabilityCalculator(db, now=now)
        assert calc.free_intervals(family.id, fresh.id) == []
        assert calc.free_intervals(family.id, old.id)
    Base.metadata.drop_all(engine); engine.dispose()


def test_overnight_preferred_hours_include_the_previous_local_day():
    engine = create_engine("sqlite+pysqlite://")
    Base.metadata.create_all(engine)
    now = datetime(2026, 12, 28, 1, tzinfo=timezone.utc)
    with Session(engine) as db:
        family = FamilyCircle(name="Overnight"); db.add(family); db.flush()
        person = Member(family_id=family.id, display_name="Night owl"); db.add(person); db.flush()
        db.add(MemberSchedulingPreference(member_id=person.id, family_id=family.id, mode=SchedulingMode.BUSY_TIME, timezone="UTC", preferred_call_start=time(22), preferred_call_end=time(6), confirmed_at=now))
        db.flush()
        free = AvailabilityCalculator(db, now=now, horizon_days=1).free_intervals(family.id, person.id)
        assert free[0] == (now, datetime(2026, 12, 28, 6, tzinfo=timezone.utc))
    Base.metadata.drop_all(engine); engine.dispose()


def test_confirmed_calls_are_removed_from_free_time_and_stale_time_is_rejected():
    engine = create_engine("sqlite+pysqlite://")
    Base.metadata.create_all(engine)
    now = datetime(2026, 12, 27, 18, 30, tzinfo=timezone.utc)
    with Session(engine) as db:
        family = FamilyCircle(name="Calls"); db.add(family); db.flush()
        a, b = Member(family_id=family.id, display_name="A"), Member(family_id=family.id, display_name="B")
        db.add_all([a, b]); db.flush()
        for member in (a, b):
            db.add(MemberSchedulingPreference(member_id=member.id, family_id=family.id, mode=SchedulingMode.BUSY_TIME, timezone="UTC", preferred_call_start=time(8), preferred_call_end=time(22), confirmed_at=now))
        call_at = datetime(2026, 12, 28, 9, tzinfo=timezone.utc)
        db.add(CallProposal(family_id=family.id, requester_id=a.id, target_id=b.id, proposed_at=call_at, status=ProposalStatus.CONFIRMED))
        db.flush()
        calc = AvailabilityCalculator(db, now=now)
        assert not calc.contains(family.id, a.id, call_at, call_at + timedelta(minutes=15))
        assert calc.contains(family.id, b.id, call_at + timedelta(minutes=15), call_at + timedelta(minutes=30))
        assert not AvailabilityCalculator(db, now=call_at + timedelta(minutes=1)).contains(family.id, a.id, call_at, call_at + timedelta(minutes=15))
    Base.metadata.drop_all(engine); engine.dispose()


def test_busy_interval_change_invalidates_pending_approval_slot():
    engine = create_engine("sqlite+pysqlite://")
    Base.metadata.create_all(engine)
    now = datetime(2026, 12, 28, 0, tzinfo=timezone.utc)
    with Session(engine) as db:
        family = FamilyCircle(name="Stale schedule"); db.add(family); db.flush()
        requester = Member(family_id=family.id, display_name="A"); target = Member(family_id=family.id, display_name="B")
        db.add_all([requester, target]); db.flush()
        for person in (requester, target):
            db.add(MemberSchedulingPreference(member_id=person.id, family_id=family.id, mode=SchedulingMode.BUSY_TIME, timezone="UTC", preferred_call_start=time(8), preferred_call_end=time(22), confirmed_at=now))
        chosen = datetime(2026, 12, 28, 9, tzinfo=timezone.utc)
        action = PendingAgentAction(family_id=family.id, requester_id=requester.id, target_id=target.id, proposed_at=chosen, duration_minutes=15, arguments_hash="x", expires_at=now + timedelta(hours=1))
        db.add(action); db.flush()
        assert _is_still_available(db, action, now)
        db.add(BusyInterval(family_id=family.id, member_id=target.id, timezone="UTC", starts_at=chosen, ends_at=chosen + timedelta(hours=1), recurrence_weekdays=None))
        db.flush()
        assert not _is_still_available(db, action, now)
    Base.metadata.drop_all(engine); engine.dispose()
