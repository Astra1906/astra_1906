import re
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Callable, Type
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import FAMILY_TIME_WINDOWS
from backend.availability import AvailabilityCalculator
from backend.models import FamilyEvent, FamilyUpdate, Member, UpdateStatus

DEFAULT_CALL_MINUTES = 15


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ResolveMemberArgs(ToolArgs):
    query: str = Field(min_length=1, max_length=120)


class MemberListArgs(ToolArgs):
    query: str | None = Field(default=None, max_length=120)


class ReadMemoryArgs(ToolArgs):
    query: str | None = Field(default=None, max_length=250)
    limit: int = Field(default=8, ge=1, le=20)


class CommonAvailabilityArgs(ToolArgs):
    target_name: str = Field(min_length=1, max_length=120)
    preferred_time: str | None = Field(default=None, max_length=120)
    duration_minutes: int = Field(default=DEFAULT_CALL_MINUTES, ge=5, le=60)


class CandidateSlot(BaseModel):
    starts_at: datetime
    ends_at: datetime


@dataclass(frozen=True)
class TimePreference:
    day: date | None = None
    window_start: int | None = None
    window_end: int | None = None
    exact_minute: int | None = None
    ambiguous: bool = False


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    arguments: Type[BaseModel]
    run: Callable[[BaseModel], object]
    native_selectable: bool = False


def intersect_intervals(
    left: list[tuple[datetime, datetime]],
    right: list[tuple[datetime, datetime]],
    *,
    now: datetime,
    duration: timedelta = timedelta(minutes=DEFAULT_CALL_MINUTES),
    max_candidates: int = 64,
) -> list[tuple[datetime, datetime]]:
    """Return bounded deterministic slots from any pair of aware intervals."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    def utc(value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("availability intervals must be timezone-aware")
        return value.astimezone(timezone.utc)

    candidates: set[tuple[datetime, datetime]] = set()
    current = utc(now)
    for left_start, left_end in left:
        for right_start, right_end in right:
            start = max(utc(left_start), utc(right_start), current)
            end = min(utc(left_end), utc(right_end))
            if end - start < duration:
                continue
            slot_start = start
            overlap_slots = 0
            while slot_start + duration <= end and len(candidates) < max_candidates and overlap_slots < 2:
                candidates.add((slot_start, slot_start + duration))
                slot_start += duration
                overlap_slots += 1
    return sorted(candidates)[:max_candidates]


def parse_preference(value: str | None, *, now: datetime, family_timezone: ZoneInfo, windows: dict | None = None) -> tuple[date | None, int | None, bool]:
    """Compatibility tuple for exact-only caller code; named windows use resolve_time_preference."""
    resolved = resolve_time_preference(value, now=now, family_timezone=family_timezone, windows=windows)
    return resolved.day, resolved.exact_minute, resolved.ambiguous


def resolve_time_preference(value: str | None, *, now: datetime, family_timezone: ZoneInfo, windows: dict | None = None) -> TimePreference:
    """Resolve an intentionally small multilingual set of future scheduling phrases."""
    if not value or not value.strip():
        return TimePreference()
    text = unicodedata.normalize("NFKC", value.strip().casefold())
    local_now = now.astimezone(family_timezone)
    time_windows = windows or FAMILY_TIME_WINDOWS
    day = None
    window = None
    phrases = [
        ("tomorrow morning", 1, "morning"), ("कल सुबह", 1, "morning"), ("kal subah", 1, "morning"), ("उद्या सकाळी", 1, "morning"),
        ("tomorrow evening", 1, "evening"), ("कल शाम", 1, "evening"), ("kal shaam", 1, "evening"),
        ("tomorrow night", 1, "night"), ("कल रात", 1, "night"), ("kal raat", 1, "night"), ("उद्या रात्री", 1, "night"),
        ("today morning", 0, "morning"), ("आज सुबह", 0, "morning"), ("aaj subah", 0, "morning"),
        ("today evening", 0, "evening"), ("आज शाम", 0, "evening"), ("aaj shaam", 0, "evening"), ("आज संध्याकाळी", 0, "evening"),
        ("tonight", 0, "night"), ("today night", 0, "night"), ("आज रात", 0, "night"), ("आज रात्री", 0, "night"), ("aaj raat", 0, "night"),
    ]
    remaining = text
    for phrase, offset, window_name in sorted(phrases, key=lambda item: len(item[0]), reverse=True):
        if phrase in remaining:
            if window is not None:
                return TimePreference(ambiguous=True)
            day = local_now.date() + timedelta(days=offset)
            window = time_windows[window_name]
            remaining = remaining.replace(phrase, " ", 1)
            break
    if day is None:
        if re.search(r"\btoday\b|\baaj\b|आज", remaining):
            day = local_now.date()
            remaining = re.sub(r"\btoday\b|\baaj\b|आज", " ", remaining)
        elif re.search(r"\btomorrow\b|\bkal\b|कल|उद्या", remaining):
            day = local_now.date() + timedelta(days=1)
            remaining = re.sub(r"\btomorrow\b|\bkal\b|कल|उद्या", " ", remaining)
    date_match = re.search(r"\b(20\d{2})-(0[1-9]|1[0-2])-([0-2]\d|3[01])\b", text)
    if date_match:
        try:
            day = datetime.strptime(date_match.group(0), "%Y-%m-%d").date()
        except ValueError:
            return TimePreference(ambiguous=True)
        remaining = remaining.replace(date_match.group(0), " ")
    time_match = re.search(r"\b([01]\d|2[0-3]):([0-5]\d)\b", text)
    exact_minute = None
    if time_match:
        exact_minute = int(time_match.group(1)) * 60 + int(time_match.group(2))
        remaining = remaining.replace(time_match.group(0), " ")
    timezone_matches = re.findall(
        r"(?<![A-Za-z0-9_])([A-Za-z_+-]+/[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*)(?![A-Za-z0-9_])",
        value.strip(),
        flags=re.IGNORECASE,
    )
    if timezone_matches:
        if len(timezone_matches) != 1 or exact_minute is None:
            return TimePreference(ambiguous=True)
        try:
            requested_timezone = ZoneInfo(timezone_matches[0])
        except ZoneInfoNotFoundError:
            return TimePreference(ambiguous=True)
        requested_day = day or local_now.date()
        requested_minute = exact_minute if exact_minute is not None else 0
        requested_wall_time = datetime.combine(
            requested_day,
            time(hour=requested_minute // 60, minute=requested_minute % 60),
        )
        first = requested_wall_time.replace(tzinfo=requested_timezone, fold=0)
        second = requested_wall_time.replace(tzinfo=requested_timezone, fold=1)
        first_utc = first.astimezone(timezone.utc)
        second_utc = second.astimezone(timezone.utc)
        if first_utc.astimezone(requested_timezone).replace(tzinfo=None) != requested_wall_time:
            return TimePreference(ambiguous=True)
        if first.utcoffset() != second.utcoffset() and first_utc != second_utc:
            return TimePreference(ambiguous=True)
        converted = first.astimezone(family_timezone)
        day = converted.date()
        exact_minute = converted.hour * 60 + converted.minute
        remaining = remaining.replace(timezone_matches[0].casefold(), " ", 1)
    leftover = re.sub(r"\b(at|on|around|today|tomorrow)\b|आज|उद्या|कल|आज|aaj|kal", " ", remaining)
    leftover = re.sub(r"[^a-z0-9]+", "", leftover)
    if leftover:
        return TimePreference(ambiguous=True)
    if exact_minute is not None:
        if window is not None and not (window[0] <= exact_minute < window[1]):
            return TimePreference(ambiguous=True)
        return TimePreference(day=day or local_now.date(), exact_minute=exact_minute)
    if day is None:
        return TimePreference(ambiguous=True)
    return TimePreference(day=day, window_start=window[0] if window else 0, window_end=window[1] if window else 24 * 60)


class FamilyToolbox:
    """Tools always scope database reads using backend-resolved actor context."""

    def __init__(self, db: Session, *, actor: Member, family_timezone: str = "Asia/Kolkata", time_windows: dict | None = None):
        self.db = db
        self.actor = actor
        self.timezone = ZoneInfo(family_timezone)
        self.time_windows = time_windows or FAMILY_TIME_WINDOWS
        self.registry: dict[str, ToolSpec] = {
            "resolve_family_member": ToolSpec("resolve_family_member", "Resolve a family member by name in the current family", ResolveMemberArgs, self.resolve_member),
            "list_family_members": ToolSpec("list_family_members", "List members of the current family", MemberListArgs, self.list_members, True),
            "read_family_updates": ToolSpec("read_family_updates", "Read approved updates from the current family", ReadMemoryArgs, self.read_updates, True),
            "read_family_events": ToolSpec("read_family_events", "Read events from the current family", ReadMemoryArgs, self.read_events, True),
            "read_shared_availability": ToolSpec("read_shared_availability", "Read confirmed availability in the current family", CommonAvailabilityArgs, self.read_shared_availability, True),
            "find_common_availability": ToolSpec("find_common_availability", "Find deterministic shared call slots for the current actor and a named family member", CommonAvailabilityArgs, self.find_common_availability),
        }

    def invoke(self, name: str, raw_arguments: dict) -> object:
        spec = self.registry.get(name)
        if spec is None:
            raise ValueError("Tool is not allowlisted")
        args = spec.arguments.model_validate(raw_arguments)
        return spec.run(args)

    def resolve_member(self, args: ResolveMemberArgs) -> dict:
        members = self.db.scalars(select(Member).where(Member.family_id == self.actor.family_id, Member.active.is_(True))).all()
        query = " ".join(args.query.casefold().split())
        exact = [member for member in members if " ".join(member.display_name.casefold().split()) == query]
        matches = exact or [member for member in members if query in member.display_name.casefold()]
        return {"matches": [{"id": str(item.id), "display_name": item.display_name} for item in matches]}

    def list_members(self, args: MemberListArgs) -> list[dict]:
        members = self.db.scalars(select(Member).where(Member.family_id == self.actor.family_id, Member.active.is_(True)).order_by(Member.display_name)).all()
        if args.query:
            q = args.query.casefold()
            members = [member for member in members if q in member.display_name.casefold()]
        return [{"display_name": m.display_name} for m in members]

    def read_updates(self, args: ReadMemoryArgs) -> list[dict]:
        rows = self.db.scalars(select(FamilyUpdate).where(FamilyUpdate.family_id == self.actor.family_id, FamilyUpdate.status == UpdateStatus.APPROVED).order_by(FamilyUpdate.created_at.desc()).limit(args.limit)).all()
        return [{"content": row.content, "created_at": row.created_at.isoformat()} for row in rows]

    def read_events(self, args: ReadMemoryArgs) -> list[dict]:
        rows = self.db.scalars(select(FamilyEvent).where(FamilyEvent.family_id == self.actor.family_id).order_by(FamilyEvent.starts_at).limit(args.limit)).all()
        return [{"title": row.title, "starts_at": row.starts_at.isoformat()} for row in rows]

    def _availability(self, member_id: uuid.UUID, *, now: datetime | None = None) -> list[tuple[datetime, datetime]]:
        return AvailabilityCalculator(self.db, now=now).free_intervals(self.actor.family_id, member_id)

    def read_shared_availability(self, args: CommonAvailabilityArgs) -> dict:
        result = self.find_common_availability(args)
        return {"matches": result.get("matches", []), "slots": result.get("slots", []), "clarification": result.get("clarification")}

    def find_common_availability(self, args: CommonAvailabilityArgs, *, now: datetime | None = None) -> dict:
        resolved = self.resolve_member(ResolveMemberArgs(query=args.target_name))["matches"]
        if len(resolved) != 1:
            return {"matches": resolved, "slots": [], "clarification": "Which family member did you mean?" if resolved else "I could not find that family member."}
        target_id = uuid.UUID(resolved[0]["id"])
        current = now or datetime.now(timezone.utc)
        left = self._availability(self.actor.id, now=current)
        right = self._availability(target_id, now=current)
        preference = resolve_time_preference(args.preferred_time, now=current, family_timezone=self.timezone, windows=self.time_windows)
        if preference.ambiguous:
            return {"matches": resolved, "slots": [], "clarification": "Please give a date (for example tomorrow) or an exact 24-hour time (for example 18:30)."}
        if preference.day is not None:
            day_start = datetime.combine(preference.day, time.min, tzinfo=self.timezone).astimezone(timezone.utc)
            window_start = day_start + timedelta(minutes=preference.window_start or 0)
            window_end = day_start + timedelta(minutes=preference.window_end or 24 * 60)
            left = [(max(start.astimezone(timezone.utc), window_start), min(end.astimezone(timezone.utc), window_end)) for start, end in left if min(end.astimezone(timezone.utc), window_end) > max(start.astimezone(timezone.utc), window_start)]
            right = [(max(start.astimezone(timezone.utc), window_start), min(end.astimezone(timezone.utc), window_end)) for start, end in right if min(end.astimezone(timezone.utc), window_end) > max(start.astimezone(timezone.utc), window_start)]
        candidates = intersect_intervals(left, right, now=current, duration=timedelta(minutes=args.duration_minutes))
        if preference.exact_minute is not None:
            target_day = preference.day or current.astimezone(self.timezone).date()
            desired = datetime.combine(target_day, time(hour=preference.exact_minute // 60, minute=preference.exact_minute % 60), tzinfo=self.timezone).astimezone(timezone.utc)
            duration = timedelta(minutes=args.duration_minutes)
            if desired >= current.astimezone(timezone.utc) and any(
                desired >= max(a.astimezone(timezone.utc), c.astimezone(timezone.utc))
                and desired + duration <= min(b.astimezone(timezone.utc), d.astimezone(timezone.utc))
                for a, b in left for c, d in right
            ):
                candidates.append((desired, desired + duration))
            candidates = [slot for slot in candidates if slot[0] == desired]
        return {"matches": resolved, "slots": [{"starts_at": s.astimezone(self.timezone).isoformat(), "ends_at": e.astimezone(self.timezone).isoformat()} for s, e in candidates]}
