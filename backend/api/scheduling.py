import uuid
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.api.family import member_dep
from backend.config import FAMILY_TIMEZONE
from backend.availability import AvailabilityCalculator, _expanded_busy
from backend.db import get_db
from backend.models import BusyInterval, CallProposal, Member, MemberSchedulingPreference, ProposalStatus, SchedulingMode
from backend.scheduling_preferences import initialize_member_schedule
from backend.schemas.scheduling import BusyIntervalInput, BusyIntervalOut, InterpretInput, PreferenceOut, PreferencesConfirm, ScheduleDay, WeekOut
from backend.services.busy_parser import parse_busy_request
from backend.public_ai_budget import require_public_ai_requests

router = APIRouter(prefix="/api/v1/family/scheduling", tags=["scheduling"])


def _zone(value: str) -> ZoneInfo:
    try:
        return ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(status_code=422, detail="Choose a valid IANA timezone")


def _local_to_utc(value: datetime, zone: ZoneInfo) -> datetime:
    result = value.replace(tzinfo=zone, fold=0)
    if result.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != value:
        raise HTTPException(status_code=422, detail="This local time does not exist in the selected timezone")
    if result.utcoffset() != value.replace(tzinfo=zone, fold=1).utcoffset():
        raise HTTPException(status_code=422, detail="This local time is ambiguous in the selected timezone")
    return result.astimezone(timezone.utc)


def _get_pref(db: Session, member: Member):
    return db.get(MemberSchedulingPreference, member.id)


def _ensure_pref(db: Session, member: Member, zone: str):
    pref = initialize_member_schedule(db, member, zone)
    db.flush()
    return pref


@router.get("/preferences", response_model=PreferenceOut)
def preferences(member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    pref = _get_pref(db, member)
    return pref or {"mode": "busy_time", "timezone": FAMILY_TIMEZONE, "preferred_call_start": time(8), "preferred_call_end": time(22), "availability_enabled": True, "confirmed_at": None}


@router.put("/preferences/confirm", response_model=PreferenceOut)
def confirm_preferences(payload: PreferencesConfirm, member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    _zone(payload.timezone)
    if payload.preferred_call_start == payload.preferred_call_end:
        raise HTTPException(status_code=422, detail="Preferred calling hours cannot be zero length")
    pref = _ensure_pref(db, member, payload.timezone)
    pref.mode, pref.timezone = SchedulingMode.BUSY_TIME, payload.timezone
    pref.preferred_call_start, pref.preferred_call_end = payload.preferred_call_start, payload.preferred_call_end
    pref.availability_enabled = payload.availability_enabled
    pref.confirmed_at = datetime.now(timezone.utc)
    db.commit(); db.refresh(pref)
    return pref


@router.get("/busy", response_model=list[BusyIntervalOut])
def list_busy(member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    return db.scalars(select(BusyInterval).where(BusyInterval.family_id == member.family_id, BusyInterval.member_id == member.id).order_by(BusyInterval.starts_at)).all()


def _set_busy(payload: BusyIntervalInput, member: Member, row: BusyInterval | None = None):
    zone = _zone(payload.timezone)
    start_local = payload.starts_at_local
    end_local = payload.ends_at_local
    if payload.all_day:
        start_local = start_local.replace(hour=0, minute=0, second=0, microsecond=0)
        end_local = start_local + timedelta(days=1)
    elif end_local <= start_local:
        end_local += timedelta(days=1)
    start, end = _local_to_utc(start_local, zone), _local_to_utc(end_local, zone)
    if end <= start:
        raise HTTPException(status_code=422, detail="Busy interval end must be after start")
    row = row or BusyInterval(family_id=member.family_id, member_id=member.id, timezone=payload.timezone, starts_at=start, ends_at=end)
    row.timezone, row.starts_at, row.ends_at = payload.timezone, start, end
    row.recurrence_weekdays, row.recurrence_until, row.all_day = payload.recurrence_weekdays, payload.recurrence_until, payload.all_day
    return row


@router.post("/busy", response_model=BusyIntervalOut, status_code=201)
def create_busy(payload: BusyIntervalInput, member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    pref = _get_pref(db, member)
    if pref is None or pref.mode != SchedulingMode.BUSY_TIME or pref.confirmed_at is None:
        raise HTTPException(status_code=409, detail="Confirm your scheduling preferences before adding busy time")
    row = _set_busy(payload, member); db.add(row); db.commit(); db.refresh(row)
    return row


@router.put("/busy/{interval_id}", response_model=BusyIntervalOut)
def update_busy(interval_id: uuid.UUID, payload: BusyIntervalInput, member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    row = db.scalar(select(BusyInterval).where(BusyInterval.id == interval_id, BusyInterval.family_id == member.family_id, BusyInterval.member_id == member.id))
    if row is None: raise HTTPException(status_code=404, detail="Busy interval was not found")
    _set_busy(payload, member, row); db.commit(); db.refresh(row)
    return row


@router.delete("/busy/{interval_id}", status_code=204)
def delete_busy(interval_id: uuid.UUID, member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    row = db.scalar(select(BusyInterval).where(BusyInterval.id == interval_id, BusyInterval.family_id == member.family_id, BusyInterval.member_id == member.id))
    if row is None: raise HTTPException(status_code=404, detail="Busy interval was not found")
    db.delete(row); db.commit(); return Response(status_code=204)


@router.get("/week", response_model=WeekOut)
def week(week_of: date | None = None, member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    pref = _get_pref(db, member); mode = pref.mode if pref else SchedulingMode.BUSY_TIME
    tzname = pref.timezone if pref else FAMILY_TIMEZONE; zone = _zone(tzname)
    start_day = week_of or (datetime.now(zone).date() - timedelta(days=datetime.now(zone).weekday()))
    rows = db.scalars(select(BusyInterval).where(BusyInterval.family_id == member.family_id, BusyInterval.member_id == member.id)).all()
    free = AvailabilityCalculator(db).free_intervals(member.family_id, member.id)
    days = []
    for offset in range(7):
        day = start_day + timedelta(days=offset)
        day_start = datetime.combine(day, time.min, zone).astimezone(timezone.utc)
        day_end = datetime.combine(day + timedelta(days=1), time.min, zone).astimezone(timezone.utc)
        blocks = []
        for row in rows:
            for a, b in _expanded_busy(row, day - timedelta(days=1), day):
                if a < day_end and b > day_start: blocks.append({"starts_at": a.isoformat(), "ends_at": b.isoformat(), "label": "Busy"})
        calls = db.scalars(select(CallProposal).where(
            CallProposal.family_id == member.family_id,
            CallProposal.status == ProposalStatus.CONFIRMED,
            CallProposal.proposed_at >= day_start - timedelta(minutes=15),
            CallProposal.proposed_at < day_end,
            (CallProposal.requester_id == member.id) | (CallProposal.target_id == member.id),
        )).all()
        for call in calls:
            start = call.proposed_at.replace(tzinfo=timezone.utc) if call.proposed_at.tzinfo is None else call.proposed_at.astimezone(timezone.utc)
            end = start + timedelta(minutes=15)
            if start < day_end and end > day_start: blocks.append({"starts_at": start.isoformat(), "ends_at": end.isoformat(), "label": "Confirmed call"})
        blocks.sort(key=lambda item: item["starts_at"])
        intervals = [{"starts_at": max(a, day_start).isoformat(), "ends_at": min(b, day_end).isoformat()} for a, b in free if a < day_end and b > day_start]
        days.append(ScheduleDay(date=day, busy=blocks, potential_free=intervals))
    return WeekOut(mode=mode.value, timezone=tzname, preferred_call_start=pref.preferred_call_start if pref else time(8), preferred_call_end=pref.preferred_call_end if pref else time(22), days=days)


@router.post("/interpret")
def interpret(payload: InterpretInput, member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    # Extraction returns a draft only; this endpoint never writes a schedule.
    pref = _get_pref(db, member)
    local_today = datetime.now(_zone(pref.timezone if pref else FAMILY_TIMEZONE)).date()
    parsed = parse_busy_request(payload.message, today=local_today)
    if parsed:
        return {"intents": ["update_availability"], "drafts": [parsed], "requires_confirmation": True, "selection_method": "deterministic_structured_parser"}
    from backend.services.intent_service import IntentService
    require_public_ai_requests(db, 1)
    result = IntentService().extract(payload.message)
    drafts = [item.model_dump(mode="json") for item in result.availability]
    if not drafts: raise HTTPException(status_code=422, detail="I could not identify a busy time. Add a date and start and end time.")
    return {"intents": [value.value for value in result.intents], "drafts": drafts, "requires_confirmation": True, "selection_method": "sarvam_structured_intent_draft"}
