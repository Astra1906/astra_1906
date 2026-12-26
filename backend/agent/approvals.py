import hmac
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import FAMILY_TIMEZONE
from backend.agent.service import action_digest
from backend.agent.tools import intersect_intervals
from backend.models import AgentActionStatus, AvailabilitySlot, CallProposal, Member, Notification, NotificationStatus, PendingAgentAction, ProposalStatus


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _is_still_available(db: Session, action: PendingAgentAction, now: datetime) -> bool:
    rows = db.scalars(select(AvailabilitySlot).where(
        AvailabilitySlot.family_id == action.family_id,
        AvailabilitySlot.member_id.in_([action.requester_id, action.target_id]),
        AvailabilitySlot.confirmed.is_(True),
    )).all()
    left = [(_as_utc(row.starts_at), _as_utc(row.ends_at)) for row in rows if row.member_id == action.requester_id]
    right = [(_as_utc(row.starts_at), _as_utc(row.ends_at)) for row in rows if row.member_id == action.target_id]
    chosen = _as_utc(action.proposed_at)
    candidates = intersect_intervals(left, right, now=now, duration=timedelta(minutes=action.duration_minutes), max_candidates=500)
    return any(start == chosen for start, _ in candidates)


def decide_agent_action(db: Session, *, actor: Member, action_id: uuid.UUID, approved: bool, now: datetime | None = None) -> dict:
    current = now or datetime.now(timezone.utc)
    action = db.scalar(select(PendingAgentAction).where(PendingAgentAction.id == action_id).with_for_update())
    if action is None or action.family_id != actor.family_id:
        raise HTTPException(status_code=404, detail="Pending action was not found")
    if action.requester_id != actor.id:
        raise HTTPException(status_code=403, detail="Only the requesting member can decide this action")
    if action.status != AgentActionStatus.PENDING:
        raise HTTPException(status_code=409, detail="Pending action has already been decided")
    if _as_utc(action.expires_at) <= _as_utc(current):
        action.status = AgentActionStatus.EXPIRED
        db.commit()
        raise HTTPException(status_code=409, detail="Pending action expired; start a new request")

    expected_hash = action_digest(
        family_id=action.family_id, requester_id=action.requester_id, target_id=action.target_id,
        starts_at=action.proposed_at, duration_minutes=action.duration_minutes,
        starter=action.conversation_starter,
    )
    if not hmac.compare_digest(expected_hash, action.arguments_hash):
        raise HTTPException(status_code=409, detail="Pending action validation failed")
    if not approved:
        action.status = AgentActionStatus.REJECTED
        db.commit()
        return {"status": "rejected", "proposal": None}
    if not _is_still_available(db, action, current):
        action.status = AgentActionStatus.EXPIRED
        db.commit()
        raise HTTPException(status_code=409, detail="Availability changed; request a new call time")

    # Lock both participants so concurrent approvals serialize before duplicate detection.
    db.scalars(select(Member.id).where(Member.id.in_([action.requester_id, action.target_id])).order_by(Member.id).with_for_update()).all()
    duplicate = db.scalar(select(CallProposal.id).where(
        CallProposal.family_id == action.family_id,
        CallProposal.requester_id == action.requester_id,
        CallProposal.target_id == action.target_id,
        CallProposal.proposed_at == action.proposed_at,
        CallProposal.status.in_([ProposalStatus.PROPOSED, ProposalStatus.CONFIRMED, ProposalStatus.RESCHEDULE_REQUESTED]),
    ))
    if duplicate:
        action.status = AgentActionStatus.APPROVED
        db.commit()
        raise HTTPException(status_code=409, detail="An invitation for this time already exists")

    proposal = CallProposal(
        family_id=action.family_id, requester_id=action.requester_id, target_id=action.target_id,
        proposed_at=action.proposed_at, status=ProposalStatus.PROPOSED,
    )
    try:
        db.add(proposal)
        db.flush()
        target = db.get(Member, action.target_id)
        local_time = _as_utc(action.proposed_at).astimezone(ZoneInfo(FAMILY_TIMEZONE)).strftime("%A, %d %B at %H:%M")
        content = f"{actor.display_name} invited you to a 15-minute family call at {local_time}. You can accept, decline, or request another time."
        if action.conversation_starter:
            content += f" Conversation starter: {action.conversation_starter}"
        db.add(Notification(family_id=action.family_id, member_id=target.id, content=content, status=NotificationStatus.PENDING))
        action.status = AgentActionStatus.APPROVED
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="An invitation for this time already exists") from exc
    db.refresh(proposal)
    return {"status": "approved", "proposal": proposal}


def respond_to_proposal(db: Session, *, actor: Member, proposal_id: uuid.UUID, response: str) -> CallProposal:
    proposal = db.scalar(select(CallProposal).where(CallProposal.id == proposal_id).with_for_update())
    if proposal is None or proposal.family_id != actor.family_id:
        raise HTTPException(status_code=404, detail="Call proposal was not found")
    if proposal.target_id != actor.id:
        raise HTTPException(status_code=403, detail="Only the invited recipient can respond")
    if proposal.status != ProposalStatus.PROPOSED:
        raise HTTPException(status_code=409, detail="Call proposal is no longer awaiting a response")
    if response == "accept":
        if proposal.proposed_at is None:
            raise HTTPException(status_code=409, detail="Call time is missing")
        pseudo_action = PendingAgentAction(
            family_id=proposal.family_id, requester_id=proposal.requester_id, target_id=proposal.target_id,
            proposed_at=proposal.proposed_at, duration_minutes=15,
        )
        if not _is_still_available(db, pseudo_action, datetime.now(timezone.utc)):
            raise HTTPException(status_code=409, detail="Availability changed; ask the requester to propose another time")
        proposal.status = ProposalStatus.CONFIRMED
        notice = f"{actor.display_name} accepted your family call invitation."
    elif response == "decline":
        proposal.status = ProposalStatus.DECLINED
        notice = f"{actor.display_name} declined your family call invitation."
    elif response == "request_reschedule":
        proposal.status = ProposalStatus.RESCHEDULE_REQUESTED
        notice = f"{actor.display_name} asked to reschedule the family call."
    else:
        raise HTTPException(status_code=422, detail="Unsupported proposal response")
    db.add(Notification(family_id=proposal.family_id, member_id=proposal.requester_id, content=notice, status=NotificationStatus.PENDING))
    db.commit()
    db.refresh(proposal)
    return proposal
