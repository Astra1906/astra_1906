import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.config import DEMO_SESSION_TTL_HOURS, DEMO_SESSIONS_ENABLED, MAX_ACTIVE_DEMO_SESSIONS, PUBLIC_REGISTRATION_ENABLED
from backend.db import get_db
from backend.models import AvailabilitySlot, BusyInterval, CallProposal, DemoSession, FamilyCircle, FamilyEvent, FamilyInvitation, FamilyUpdate, Member, MemberRole, MemberSchedulingPreference, Notification, NotificationPreference, PendingAgentAction, ProactiveSuggestion, Reminder, UpdateStatus, User
from backend.schemas.auth import AuthTokenResponse, DemoPersonaSwitch, DemoSessionCreate, DemoSessionOut, DemoSessionStateOut, FamilyCreateRequest, InvitationCreateRequest, InvitationOut, InvitationRedeemRequest, LoginRequest, RegisterRequest, UserOut
from backend.schemas.family import CircleOut, MemberOut
from backend.security import TokenError, create_access_token, decode_access_token, hash_password, verify_password
from backend.api.identity import bearer_value, require_demo_session
from backend.api.family import member_dep
from backend.scheduling_preferences import initialize_member_schedule

router = APIRouter(prefix="/api/v1", tags=["authentication and demo sessions"])


def current_user_dep(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User:
    token = bearer_value(authorization)
    if token is None:
        raise HTTPException(status_code=401, detail="Authentication is required", headers={"WWW-Authenticate": "Bearer"})
    try:
        user_id = decode_access_token(token)
    except TokenError as exc:
        raise HTTPException(status_code=401, detail="Access token is invalid or expired", headers={"WWW-Authenticate": "Bearer"}) from exc
    user = db.get(User, user_id)
    if user is None or not user.active:
        raise HTTPException(status_code=401, detail="Access token is invalid or expired", headers={"WWW-Authenticate": "Bearer"})
    return user


def current_demo_session_dep(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> DemoSession:
    token = bearer_value(authorization)
    if token is None:
        raise HTTPException(status_code=401, detail="A demo session bearer token is required", headers={"WWW-Authenticate": "Bearer"})
    return require_demo_session(db, token)


@router.post("/auth/register", response_model=AuthTokenResponse, status_code=201)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    if not PUBLIC_REGISTRATION_ENABLED:
        raise HTTPException(status_code=404, detail="Public account registration is disabled")
    if db.scalar(select(User.id).where(User.email == payload.email)):
        raise HTTPException(status_code=409, detail="An account with that email already exists")
    user = User(email=payload.email, password_hash=hash_password(payload.password))
    db.add(user)
    try:
        db.flush()
        token, expires = create_access_token(user.id)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="An account with that email already exists") from exc
    except RuntimeError as exc:
        db.rollback()
        raise HTTPException(status_code=503, detail="Authentication is not configured") from exc
    return AuthTokenResponse(access_token=token, expires_at=datetime.fromtimestamp(expires, timezone.utc), user_id=user.id)


@router.post("/auth/login", response_model=AuthTokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not user.active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Email or password is incorrect", headers={"WWW-Authenticate": "Bearer"})
    try:
        token, expires = create_access_token(user.id)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="Authentication is not configured") from exc
    return AuthTokenResponse(access_token=token, expires_at=datetime.fromtimestamp(expires, timezone.utc), user_id=user.id)


@router.get("/auth/me", response_model=UserOut)
def who_am_i(user: User = Depends(current_user_dep), db: Session = Depends(get_db)):
    member = db.scalar(select(Member).where(Member.user_id == user.id, Member.active.is_(True)))
    return UserOut(id=user.id, email=user.email, member_id=member.id if member else None)


@router.post("/auth/families", status_code=201)
def create_family(payload: FamilyCreateRequest, user: User = Depends(current_user_dep), db: Session = Depends(get_db)):
    existing = db.scalar(select(Member.id).where(Member.user_id == user.id, Member.active.is_(True)))
    if existing is not None:
        raise HTTPException(status_code=409, detail="This account already belongs to a family")
    family = FamilyCircle(name=payload.family_name.strip())
    db.add(family)
    db.flush()
    member = Member(family_id=family.id, display_name=payload.display_name.strip(), role=MemberRole.ADMIN, user_id=user.id)
    db.add(member)
    db.flush()
    initialize_member_schedule(db, member, payload.timezone)
    db.commit()
    db.refresh(family)
    db.refresh(member)
    return {"family": CircleOut.model_validate(family), "member": MemberOut.model_validate(member)}


@router.post("/auth/invitations", response_model=InvitationOut, status_code=201)
def create_invitation(payload: InvitationCreateRequest, member: Member = Depends(member_dep), db: Session = Depends(get_db)):
    if member.role != MemberRole.ADMIN:
        raise HTTPException(status_code=403, detail="Only a family admin can create invitations")
    if db.scalar(select(DemoSession.id).where(DemoSession.family_id == member.family_id)) is not None:
        raise HTTPException(status_code=403, detail="Invitations are disabled for isolated judge demo families")
    raw = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(hours=payload.expires_in_hours)
    row = FamilyInvitation(family_id=member.family_id, created_by_member_id=member.id, code_hash=hashlib.sha256(raw.encode()).hexdigest(), expires_at=expires, max_uses=payload.max_uses)
    db.add(row)
    db.commit()
    return InvitationOut(code=raw, expires_at=expires, max_uses=payload.max_uses)


@router.post("/auth/invitations/redeem", response_model=MemberOut, status_code=201)
def redeem_invitation(payload: InvitationRedeemRequest, user: User = Depends(current_user_dep), db: Session = Depends(get_db)):
    if db.scalar(select(Member.id).where(Member.user_id == user.id, Member.active.is_(True))) is not None:
        raise HTTPException(status_code=409, detail="This account already belongs to a family")
    digest = hashlib.sha256(payload.code.encode()).hexdigest()
    invitation = db.scalar(select(FamilyInvitation).where(FamilyInvitation.code_hash == digest).with_for_update())
    now = datetime.now(timezone.utc)
    expires_at = invitation.expires_at if invitation is not None else None
    if expires_at is not None and (expires_at.tzinfo is None or expires_at.utcoffset() is None):
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if invitation is None or invitation.revoked or expires_at <= now or invitation.uses >= invitation.max_uses:
        raise HTTPException(status_code=404, detail="Invitation is invalid or expired")
    member = Member(family_id=invitation.family_id, display_name=payload.display_name.strip(), role=MemberRole.MEMBER, user_id=user.id)
    invitation.uses += 1
    db.add(member)
    try:
        db.flush()
        initialize_member_schedule(db, member, payload.timezone)
        db.commit()
        db.refresh(member)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Member could not be added; choose another display name") from exc
    return member


def _delete_demo_family(db: Session, family_id: uuid.UUID) -> None:
    # Delete in FK-safe order for both PostgreSQL and SQLite test databases.
    for model in (ProactiveSuggestion, NotificationPreference, PendingAgentAction, Notification, CallProposal, Reminder, BusyInterval, AvailabilitySlot, FamilyEvent, FamilyUpdate, FamilyInvitation, MemberSchedulingPreference, Member):
        db.execute(delete(model).where(model.family_id == family_id))
    db.execute(delete(FamilyCircle).where(FamilyCircle.id == family_id))


def cleanup_expired_demo_sessions(db: Session, *, now: datetime | None = None) -> int:
    current = now or datetime.now(timezone.utc)
    rows = db.scalars(select(DemoSession).where(DemoSession.expires_at <= current)).all()
    for row in rows:
        family_id = row.family_id
        db.execute(delete(DemoSession).where(DemoSession.id == row.id))
        _delete_demo_family(db, family_id)
    if rows:
        db.commit()
    return len(rows)


def _demo_family(db: Session, timezone_hint: str | None = None) -> tuple[FamilyCircle, Member, list[Member]]:
    suffix = secrets.token_hex(4)
    family = FamilyCircle(name=f"Demo family {suffix}")
    db.add(family)
    db.flush()
    actor = Member(family_id=family.id, display_name="Asha", role=MemberRole.ADMIN)
    ravi = Member(family_id=family.id, display_name="Ravi")
    meera = Member(family_id=family.id, display_name="Meera")
    db.add_all([actor, ravi, meera])
    db.flush()
    for item in (actor, ravi, meera):
        initialize_member_schedule(db, item, timezone_hint)
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    start = now + timedelta(days=1)
    db.add_all([
        FamilyUpdate(family_id=family.id, author_id=ravi.id, content="Ravi planted a basil seedling on the balcony this week.", status=UpdateStatus.APPROVED),
        FamilyEvent(family_id=family.id, title="Meera's music recital", starts_at=start + timedelta(days=1)),
    ])
    return family, actor, [actor, ravi, meera]


@router.post("/demo/sessions", response_model=DemoSessionOut, status_code=201)
def create_demo_session(payload: DemoSessionCreate | None = None, db: Session = Depends(get_db)):
    if not DEMO_SESSIONS_ENABLED:
        raise HTTPException(status_code=404, detail="Judge demo sessions are disabled")
    cleanup_expired_demo_sessions(db)
    active = db.scalar(select(func.count()).select_from(DemoSession).where(DemoSession.expires_at > datetime.now(timezone.utc))) or 0
    if active >= MAX_ACTIVE_DEMO_SESSIONS:
        raise HTTPException(status_code=503, detail="Demo capacity is temporarily full")
    family, actor, members = _demo_family(db, payload.timezone if payload else None)
    raw = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(hours=DEMO_SESSION_TTL_HOURS)
    db.add(DemoSession(token_hash=hashlib.sha256(raw.encode()).hexdigest(), family_id=family.id, current_member_id=actor.id, expires_at=expires))
    db.commit()
    return DemoSessionOut(access_token=raw, expires_at=expires, family_id=family.id, current_member_id=actor.id, members=[{"id": str(member.id), "display_name": member.display_name, "role": member.role.value} for member in members])


@router.post("/demo/sessions/switch", response_model=DemoSessionStateOut)
def switch_demo_persona(payload: DemoPersonaSwitch, session: DemoSession = Depends(current_demo_session_dep), db: Session = Depends(get_db)):
    member = db.scalar(select(Member).where(Member.id == payload.member_id, Member.family_id == session.family_id, Member.active.is_(True)))
    if member is None:
        raise HTTPException(status_code=404, detail="Persona is not part of this demo session")
    session.current_member_id = member.id
    db.commit()
    family_members = db.scalars(select(Member).where(Member.family_id == session.family_id, Member.active.is_(True)).order_by(Member.display_name)).all()
    return DemoSessionStateOut(expires_at=session.expires_at, family_id=session.family_id, current_member_id=member.id, members=[{"id": str(item.id), "display_name": item.display_name, "role": item.role.value} for item in family_members])


@router.delete("/demo/sessions/current", status_code=204)
def delete_demo_session(session: DemoSession = Depends(current_demo_session_dep), db: Session = Depends(get_db)):
    family_id = session.family_id
    db.execute(delete(DemoSession).where(DemoSession.id == session.id))
    _delete_demo_family(db, family_id)
    db.commit()
