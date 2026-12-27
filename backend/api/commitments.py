import uuid
import hashlib
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.api.family import member_dep
from backend.db import get_db
from backend.models import CommitmentStatus, FamilyCommitment, FamilyEvent, FamilyUpdate, Member, UpdateStatus
from backend.schemas.commitments import CommitmentConfirm, CommitmentOut, RemindLater

router = APIRouter(prefix="/api/v1/commitments", tags=["commitments"])


def _resolved_due(db: Session, row: FamilyCommitment) -> datetime | None:
    if row.due_at is not None:
        return row.due_at.replace(tzinfo=timezone.utc) if row.due_at.tzinfo is None else row.due_at.astimezone(timezone.utc)
    if row.source_event_id is None or row.event_offset_minutes is None:
        return None
    event = db.scalar(select(FamilyEvent).where(FamilyEvent.id == row.source_event_id, FamilyEvent.family_id == row.family_id))
    if event is None:
        return None
    start = event.starts_at.replace(tzinfo=timezone.utc) if event.starts_at.tzinfo is None else event.starts_at.astimezone(timezone.utc)
    return start + timedelta(minutes=row.event_offset_minutes)


def _out(db: Session, row: FamilyCommitment, now: datetime | None = None) -> CommitmentOut:
    due = _resolved_due(db, row)
    current = now or datetime.now(timezone.utc)
    owner = db.get(Member, row.owner_id)
    target = db.get(Member, row.target_id) if row.target_id else None
    event = db.get(FamilyEvent, row.source_event_id) if row.source_event_id else None
    pending = row.status == CommitmentStatus.PENDING
    is_due = pending and due is not None and due <= current and due > current - timedelta(days=1)
    is_overdue = pending and due is not None and due <= current - timedelta(days=1)
    return CommitmentOut(
        id=row.id, owner_id=row.owner_id, owner_name=owner.display_name if owner else "Family member",
        target_id=row.target_id, target_name=target.display_name if target else None, description=row.description,
        source_update_id=row.source_update_id, source_event_id=row.source_event_id,
        source_event_title=event.title if event else None, source_context=row.source_context, due_at=due, event_offset_minutes=row.event_offset_minutes,
        status=row.status.value, created_at=row.created_at, completed_at=row.completed_at,
        is_due=is_due, is_overdue=is_overdue,
    )


@router.get("", response_model=list[CommitmentOut])
def list_commitments(member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    rows = db.scalars(select(FamilyCommitment).where(FamilyCommitment.family_id == member.family_id).order_by(FamilyCommitment.created_at.desc())).all()
    return [_out(db, row) for row in rows]


@router.post("/confirm", response_model=CommitmentOut, status_code=201)
def confirm_commitment(payload: CommitmentConfirm, member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    target_id = None
    if payload.target_name:
        matches = db.scalars(select(Member).where(Member.family_id == member.family_id, Member.active.is_(True), func.lower(Member.display_name) == payload.target_name.strip().lower())).all()
        if len(matches) != 1:
            raise HTTPException(status_code=422, detail="Choose one active family member as the commitment target")
        target_id = matches[0].id
        if target_id == member.id:
            raise HTTPException(status_code=422, detail="The target must be another family member")
    event_id = None
    if payload.source_event_title:
        events = db.scalars(select(FamilyEvent).where(FamilyEvent.family_id == member.family_id, func.lower(FamilyEvent.title).contains(payload.source_event_title.strip().lower())).limit(3)).all()
        if payload.event_offset_minutes is not None and len(events) != 1:
            raise HTTPException(status_code=422, detail="The referenced family event could not be uniquely verified")
        if len(events) == 1:
            event_id = events[0].id
    if payload.source_update_id:
        update = db.scalar(select(FamilyUpdate).where(FamilyUpdate.id == payload.source_update_id, FamilyUpdate.family_id == member.family_id, FamilyUpdate.status == UpdateStatus.APPROVED))
        if update is None:
            raise HTTPException(status_code=422, detail="The referenced approved family update was not found")
    dedupe_key = hashlib.sha256(f"{member.family_id}:{member.id}:{target_id}:{' '.join(payload.description.casefold().split())}".encode()).hexdigest()
    duplicate = db.scalar(select(FamilyCommitment.id).where(FamilyCommitment.family_id == member.family_id, FamilyCommitment.owner_id == member.id, FamilyCommitment.dedupe_key == dedupe_key, FamilyCommitment.status == CommitmentStatus.PENDING))
    if duplicate:
        raise HTTPException(status_code=409, detail="An active promise with this description already exists")
    row = FamilyCommitment(
        family_id=member.family_id, owner_id=member.id, target_id=target_id, description=payload.description.strip(),
        dedupe_key=dedupe_key,
        source_context=payload.source_context or (payload.source_event_title if event_id is None else None),
        source_update_id=payload.source_update_id, source_event_id=event_id,
        due_at=payload.due_at.astimezone(timezone.utc) if payload.due_at else None,
        event_offset_minutes=payload.event_offset_minutes,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="An active promise with this description already exists") from exc
    db.refresh(row)
    return _out(db, row)


def _owned_pending(db: Session, member: Member, commitment_id: uuid.UUID) -> FamilyCommitment:
    row = db.scalar(select(FamilyCommitment).where(FamilyCommitment.id == commitment_id, FamilyCommitment.family_id == member.family_id).with_for_update())
    if row is None:
        raise HTTPException(status_code=404, detail="Commitment was not found")
    if row.owner_id != member.id:
        raise HTTPException(status_code=403, detail="Only its owner can change this commitment")
    if row.status != CommitmentStatus.PENDING:
        raise HTTPException(status_code=409, detail="Commitment is no longer pending")
    return row


@router.post("/{commitment_id}/fulfilled", response_model=CommitmentOut)
def fulfill(commitment_id: uuid.UUID, member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    row = _owned_pending(db, member, commitment_id)
    row.status = CommitmentStatus.FULFILLED; row.completed_at = datetime.now(timezone.utc)
    db.commit(); db.refresh(row)
    return _out(db, row)


@router.post("/{commitment_id}/dismiss", response_model=CommitmentOut)
def dismiss(commitment_id: uuid.UUID, member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    row = _owned_pending(db, member, commitment_id)
    row.status = CommitmentStatus.DISMISSED
    db.commit(); db.refresh(row)
    return _out(db, row)


@router.post("/{commitment_id}/remind-later", response_model=CommitmentOut)
def remind_later(commitment_id: uuid.UUID, payload: RemindLater, member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    row = _owned_pending(db, member, commitment_id)
    due = payload.due_at.astimezone(timezone.utc)
    if due <= datetime.now(timezone.utc):
        raise HTTPException(status_code=422, detail="Choose a future reminder time")
    row.due_at = due
    row.event_offset_minutes = None
    db.commit(); db.refresh(row)
    return _out(db, row)
