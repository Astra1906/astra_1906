"""Deterministic member availability derived from legacy slots or busy blocks."""
from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from backend.config import FAMILY_TIMEZONE
from backend.models import AvailabilitySlot, BusyInterval, CallProposal, MemberSchedulingPreference, ProposalStatus, SchedulingMode

HORIZON_DAYS = 21


def merge(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    values = sorted((a.astimezone(timezone.utc), b.astimezone(timezone.utc)) for a, b in intervals if b > a)
    result: list[tuple[datetime, datetime]] = []
    for start, end in values:
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(result[-1][1], end))
        else:
            result.append((start, end))
    return result


def subtract(windows: list[tuple[datetime, datetime]], blocks: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    remaining = merge(windows)
    for block_start, block_end in merge(blocks):
        next_values = []
        for start, end in remaining:
            if block_end <= start or block_start >= end:
                next_values.append((start, end))
            else:
                if start < block_start:
                    next_values.append((start, block_start))
                if block_end < end:
                    next_values.append((block_end, end))
        remaining = next_values
    return remaining


def _localize(day: date, wall: time, zone: ZoneInfo) -> datetime:
    naive = datetime.combine(day, wall)
    # fold=0 gives deterministic handling of repeated wall times; roundtrip rejects DST gaps.
    value = naive.replace(tzinfo=zone, fold=0)
    if value.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != naive:
        raise ValueError("A recurring busy time falls in a daylight-saving clock gap")
    return value.astimezone(timezone.utc)


def _expanded_busy(row: BusyInterval, start_day: date, end_day: date) -> list[tuple[datetime, datetime]]:
    zone = ZoneInfo(row.timezone)
    stored_start = row.starts_at.replace(tzinfo=timezone.utc) if row.starts_at.tzinfo is None else row.starts_at.astimezone(timezone.utc)
    stored_end = row.ends_at.replace(tzinfo=timezone.utc) if row.ends_at.tzinfo is None else row.ends_at.astimezone(timezone.utc)
    local_start = stored_start.astimezone(zone)
    local_end = stored_end.astimezone(zone)
    if row.recurrence_weekdays is None:
        return [(stored_start, stored_end)]
    duration = local_end.replace(tzinfo=None) - local_start.replace(tzinfo=None)
    values = []
    day = start_day
    weekdays = set(row.recurrence_weekdays)
    while day <= end_day:
        if day.weekday() in weekdays and (row.recurrence_until is None or day <= row.recurrence_until):
            try:
                start = _localize(day, local_start.timetz().replace(tzinfo=None), zone)
                end_wall = datetime.combine(day, local_start.timetz().replace(tzinfo=None)) + duration
                end = _localize(end_wall.date(), end_wall.time(), zone)
            except ValueError:
                day += timedelta(days=1)
                continue
            if end > start:
                values.append((start, end))
        day += timedelta(days=1)
    return values


class AvailabilityCalculator:
    def __init__(self, db: Session, *, now: datetime | None = None, horizon_days: int = HORIZON_DAYS):
        self.db = db
        self.now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        self.end = self.now + timedelta(days=max(1, min(horizon_days, 60)))

    def preference(self, member_id: uuid.UUID) -> MemberSchedulingPreference | None:
        return self.db.get(MemberSchedulingPreference, member_id)

    def free_intervals(self, family_id: uuid.UUID, member_id: uuid.UUID) -> list[tuple[datetime, datetime]]:
        pref = self.preference(member_id)
        if pref is None:
            legacy_slot_id = self.db.scalar(select(AvailabilitySlot.id).where(
                AvailabilitySlot.family_id == family_id, AvailabilitySlot.member_id == member_id,
                AvailabilitySlot.confirmed.is_(True), AvailabilitySlot.ends_at > self.now,
                AvailabilitySlot.starts_at < self.end,
            ).limit(1))
            # Keep old confirmed slots explicit; a member without those rows gets the
            # new defaults even when a deployment has not yet completed its backfill.
            mode = SchedulingMode.LEGACY_EXPLICIT if legacy_slot_id else SchedulingMode.BUSY_TIME
        else:
            if not pref.availability_enabled:
                return []
            mode = pref.mode
        if mode == SchedulingMode.UNCONFIGURED:
            return []
        if mode == SchedulingMode.LEGACY_EXPLICIT:
            slots = self.db.scalars(select(AvailabilitySlot).where(
                AvailabilitySlot.family_id == family_id, AvailabilitySlot.member_id == member_id,
                AvailabilitySlot.confirmed.is_(True), AvailabilitySlot.ends_at > self.now,
                AvailabilitySlot.starts_at < self.end,
            )).all()
            windows = [(max(x.starts_at.replace(tzinfo=timezone.utc) if x.starts_at.tzinfo is None else x.starts_at.astimezone(timezone.utc), self.now), min(x.ends_at.replace(tzinfo=timezone.utc) if x.ends_at.tzinfo is None else x.ends_at.astimezone(timezone.utc), self.end)) for x in slots]
        else:
            zone = ZoneInfo(pref.timezone if pref else FAMILY_TIMEZONE)
            preferred_start = pref.preferred_call_start if pref else time(8)
            preferred_end = pref.preferred_call_end if pref else time(22)
            local_first = self.now.astimezone(zone).date()
            local_last = self.end.astimezone(zone).date()
            windows = []
            day = local_first - timedelta(days=1) if preferred_end <= preferred_start else local_first
            while day <= local_last:
                try:
                    start = _localize(day, preferred_start, zone)
                    end_day = day + (timedelta(days=1) if preferred_end <= preferred_start else timedelta())
                    end = _localize(end_day, preferred_end, zone)
                except ValueError:
                    day += timedelta(days=1)
                    continue
                if end > self.now and start < self.end:
                    windows.append((max(start, self.now), min(end, self.end)))
                day += timedelta(days=1)
            rows = self.db.scalars(select(BusyInterval).where(
                BusyInterval.family_id == family_id, BusyInterval.member_id == member_id,
                or_(BusyInterval.recurrence_weekdays.is_not(None),
                    (BusyInterval.starts_at < self.end) & (BusyInterval.ends_at > self.now)),
            )).all()
            blocks = []
            for row in rows:
                blocks.extend(_expanded_busy(row, local_first - timedelta(days=1), local_last + timedelta(days=1)))
            windows = subtract(windows, blocks)

        confirmed = self.db.scalars(select(CallProposal).where(
            CallProposal.family_id == family_id,
            CallProposal.status == ProposalStatus.CONFIRMED,
            CallProposal.proposed_at >= self.now - timedelta(minutes=15),
            CallProposal.proposed_at < self.end,
        )).all()
        call_blocks = []
        for proposal in confirmed:
            proposed = proposal.proposed_at.replace(tzinfo=timezone.utc) if proposal.proposed_at.tzinfo is None else proposal.proposed_at.astimezone(timezone.utc)
            if member_id in (proposal.requester_id, proposal.target_id) and proposed + timedelta(minutes=15) > self.now:
                call_blocks.append((proposed, proposed + timedelta(minutes=15)))
        return subtract(windows, call_blocks)

    def contains(self, family_id: uuid.UUID, member_id: uuid.UUID, start: datetime, end: datetime) -> bool:
        current = self.now
        a, b = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
        return a >= current and any(a >= left and b <= right for left, right in self.free_intervals(family_id, member_id))
