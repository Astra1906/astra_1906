"""Safe default scheduling preferences for newly created family members."""

from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session

from backend.config import FAMILY_TIMEZONE
from backend.models import Member, MemberSchedulingPreference, SchedulingMode


def resolve_member_timezone(candidate: str | None) -> str:
    """Prefer a validated device timezone, then the configured application zone."""
    for value in (candidate, FAMILY_TIMEZONE, "UTC"):
        if not value:
            continue
        try:
            ZoneInfo(value)
            return value
        except (ZoneInfoNotFoundError, ValueError):
            continue
    return "UTC"


def initialize_member_schedule(db: Session, member: Member, timezone_hint: str | None = None) -> MemberSchedulingPreference:
    """Add default busy-time preferences, leaving an existing preference untouched."""
    existing = db.get(MemberSchedulingPreference, member.id)
    if existing is not None:
        return existing
    preference = MemberSchedulingPreference(
        member_id=member.id,
        family_id=member.family_id,
        mode=SchedulingMode.BUSY_TIME,
        timezone=resolve_member_timezone(timezone_hint),
        preferred_call_start=time(8),
        preferred_call_end=time(22),
        availability_enabled=True,
        confirmed_at=datetime.now(timezone.utc),
    )
    db.add(preference)
    return preference

