import logging
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from backend.config import APP_ENV, DEMO_IDENTITY_ENABLED
from backend.db import get_db
from backend.models import AvailabilitySlot, FamilyCircle, FamilyEvent, FamilyUpdate, Member, MemberRole, UpdateStatus
from backend.schemas.family import AvailabilityConfirmation, AvailabilityOut, CircleOut, DemoFamilyCreate, EventOut, MemberCreate, MemberOut, UpdateConfirmation, UpdateOut
from backend.api.identity import resolve_member
from backend.scheduling_preferences import initialize_member_schedule
from backend.observability import log_failure

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/family", tags=["family"])


def current_member(db: Session, authorization: str | None, x_demo_member_id: str | None) -> Member:
    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(status_code=401, detail="A valid bearer token is required", headers={"WWW-Authenticate": "Bearer"})
        return resolve_member(db, token.strip())
    if x_demo_member_id and DEMO_IDENTITY_ENABLED and APP_ENV == "development":
        try:
            member_id = uuid.UUID(x_demo_member_id)
        except ValueError:
            raise HTTPException(status_code=401, detail="A valid demo identity is required")
        member = db.get(Member, member_id)
        if member is not None and member.active:
            return member
    raise HTTPException(status_code=401, detail="Authentication is required", headers={"WWW-Authenticate": "Bearer"})


def member_dep(db: Session = Depends(get_db), authorization: str | None = Header(default=None), x_demo_member_id: str | None = Header(default=None)) -> Member:
    return current_member(db, authorization, x_demo_member_id)


@router.post("/demo", status_code=201)
def create_demo_family(payload: DemoFamilyCreate, db: Session = Depends(get_db)):
    if not DEMO_IDENTITY_ENABLED or APP_ENV != "development":
        raise HTTPException(status_code=404, detail="Demo family creation is disabled")
    family = FamilyCircle(name=payload.family_name.strip())
    db.add(family)
    db.flush()
    member = Member(family_id=family.id, display_name=payload.member_name.strip(), role=MemberRole.ADMIN)
    db.add(member)
    db.flush()
    initialize_member_schedule(db, member, payload.timezone)
    db.commit()
    db.refresh(family)
    db.refresh(member)
    return {"family": CircleOut.model_validate(family), "member": MemberOut.model_validate(member)}


@router.get("/me", response_model=CircleOut)
def my_family(member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    return db.get(FamilyCircle, member.family_id)


@router.get("/members", response_model=list[MemberOut])
def list_members(member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    return db.scalars(select(Member).where(Member.family_id == member.family_id, Member.active.is_(True)).order_by(Member.display_name)).all()


@router.post("/members", response_model=MemberOut, status_code=201)
def add_member(payload: MemberCreate, member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    if member.role != MemberRole.ADMIN:
        raise HTTPException(status_code=403, detail="Only a family admin can add members")
    new_member = Member(family_id=member.family_id, display_name=payload.display_name.strip())
    db.add(new_member)
    try:
        db.flush()
        initialize_member_schedule(db, new_member, payload.timezone)
        db.commit()
        db.refresh(new_member)
    except Exception as exc:
        db.rollback()
        log_failure(logger, "Member creation failed")
        raise HTTPException(status_code=409, detail="Member could not be created") from exc
    return new_member


@router.get("/updates", response_model=list[UpdateOut])
def list_updates(member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    return db.scalars(select(FamilyUpdate).where(FamilyUpdate.family_id == member.family_id, FamilyUpdate.status == UpdateStatus.APPROVED).order_by(FamilyUpdate.created_at.desc())).all()


@router.post("/updates/confirm", response_model=UpdateOut, status_code=201)
def confirm_update(payload: UpdateConfirmation, member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    update = FamilyUpdate(family_id=member.family_id, author_id=member.id, content=payload.content.strip(), status=UpdateStatus.APPROVED)
    db.add(update)
    db.commit()
    db.refresh(update)
    return update


@router.get("/events", response_model=list[EventOut])
def list_events(member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    return db.scalars(select(FamilyEvent).where(FamilyEvent.family_id == member.family_id).order_by(FamilyEvent.starts_at)).all()


@router.get("/availability", response_model=list[AvailabilityOut])
def list_availability(member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    return db.scalars(select(AvailabilitySlot).where(AvailabilitySlot.family_id == member.family_id, AvailabilitySlot.confirmed.is_(True)).order_by(AvailabilitySlot.starts_at)).all()


@router.post("/availability/confirm", response_model=AvailabilityOut, status_code=201)
def confirm_availability(payload: AvailabilityConfirmation, member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    slot = AvailabilitySlot(family_id=member.family_id, member_id=member.id, starts_at=payload.starts_at, ends_at=payload.ends_at, confirmed=True)
    db.add(slot)
    db.commit()
    db.refresh(slot)
    return slot
