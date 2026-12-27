import base64
import logging
import os
import tempfile
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from backend.audio_formats import has_audio_container_signature, read_audio_header, supported_audio_extension
from backend.agent.approvals import cancel_confirmed_proposal, decide_agent_action, respond_to_proposal
from backend.agent.service import AgentService
from backend.api.dependencies import get_voice_service
from backend.api.family import member_dep
from backend.api.voice import CHUNK_SIZE, MAX_UPLOAD_BYTES
from backend.languages import get_language
from backend.db import get_db
from backend.models import CallProposal, Member, Notification, ProposalStatus
from backend.schemas.agent import ActionDecision, AgentInteractionRequest, AgentInteractionResponse, AgentVoiceResponse, CallProposalOut, NotificationOut, ProposalResponseRequest
from backend.services.voice_service import VoiceService
from backend.public_ai_budget import require_public_ai_requests
from backend.observability import log_failure

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/agent", tags=["agent"])


@router.post("/interactions", response_model=AgentInteractionResponse)
def start_text_interaction(payload: AgentInteractionRequest, actor: Member = Depends(member_dep), db: Session = Depends(get_db)):
    require_public_ai_requests(db, 6)
    try:
        return AgentService(db, actor).run(payload.message)
    except Exception as exc:
        log_failure(logger, "Agent interaction failed")
        raise HTTPException(status_code=502, detail="Agent interaction is temporarily unavailable") from exc


@router.post("/interactions/voice", response_model=AgentVoiceResponse)
async def start_voice_interaction(
    file: UploadFile = File(...),
    language_code: str = Form("hi-IN"),
    actor: Member = Depends(member_dep),
    db: Session = Depends(get_db),
    voice: VoiceService = Depends(get_voice_service),
):
    extension = supported_audio_extension(file.filename, file.content_type)
    if extension is None:
        await file.close()
        raise HTTPException(status_code=415, detail="Unsupported audio format")
    language = get_language(language_code)
    if language is None:
        await file.close()
        raise HTTPException(status_code=422, detail="Unsupported language")
    path = None
    output_path = None
    try:
        handle = tempfile.NamedTemporaryFile(prefix="gharconnect-agent-upload-", suffix=extension, delete=False)
        path = handle.name
        size = 0
        with handle:
            while chunk := await file.read(CHUNK_SIZE):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="Audio upload exceeds the 15 MiB limit")
                handle.write(chunk)
        if not size:
            raise HTTPException(status_code=400, detail="Audio upload is empty")
        header = await run_in_threadpool(read_audio_header, path)
        if not has_audio_container_signature(extension, header):
            raise HTTPException(status_code=400, detail="Audio recording is unreadable. Please record it again.")
        require_public_ai_requests(db, 8)
        transcript = await run_in_threadpool(voice.stt.transcribe, path, language_code)
        result = await run_in_threadpool(AgentService(db, actor).run, transcript)
        output_handle = tempfile.NamedTemporaryFile(prefix="gharconnect-agent-response-", suffix=".wav", delete=False)
        output_path = output_handle.name
        output_handle.close()
        await run_in_threadpool(voice.tts.synthesize, result["response_text"], output_path, language_code, language["speaker"])
        response_audio = await run_in_threadpool(Path(output_path).read_bytes)
        # Transcript stays in this response to the requester; it is never stored or sent to the recipient.
        return {**result, "transcript": transcript, "response_audio_base64": base64.b64encode(response_audio).decode("ascii")}
    except HTTPException:
        raise
    except Exception as exc:
        log_failure(logger, "Agent voice interaction failed")
        raise HTTPException(status_code=502, detail="Voice interaction is temporarily unavailable") from exc
    finally:
        await file.close()
        for temporary_path in (path, output_path):
            if not temporary_path:
                continue
            try:
                os.unlink(temporary_path)
            except FileNotFoundError:
                pass
            except OSError:
                logger.warning("Could not remove temporary agent upload")


@router.post("/actions/{action_id}/decision")
def decide_action(action_id: uuid.UUID, payload: ActionDecision, actor: Member = Depends(member_dep), db: Session = Depends(get_db)):
    return decide_agent_action(db, actor=actor, action_id=action_id, approved=payload.approved)


@router.get("/call-proposals", response_model=list[CallProposalOut])
def list_call_proposals(direction: Literal["incoming", "outgoing"] = Query("incoming"), actor: Member = Depends(member_dep), db: Session = Depends(get_db)):
    participant_column = CallProposal.target_id if direction == "incoming" else CallProposal.requester_id
    return db.scalars(select(CallProposal).where(CallProposal.family_id == actor.family_id, participant_column == actor.id).order_by(CallProposal.created_at.desc())).all()


@router.post("/call-proposals/{proposal_id}/response", response_model=CallProposalOut)
def call_proposal_response(proposal_id: uuid.UUID, payload: ProposalResponseRequest, actor: Member = Depends(member_dep), db: Session = Depends(get_db)):
    return respond_to_proposal(db, actor=actor, proposal_id=proposal_id, response=payload.response.value)


@router.post("/call-proposals/{proposal_id}/reschedule", response_model=AgentInteractionResponse)
def propose_revised_call_time(proposal_id: uuid.UUID, payload: AgentInteractionRequest, actor: Member = Depends(member_dep), db: Session = Depends(get_db)):
    proposal = db.scalar(select(CallProposal).where(CallProposal.id == proposal_id))
    if proposal is None or proposal.family_id != actor.family_id:
        raise HTTPException(status_code=404, detail="Call proposal was not found")
    if actor.id not in (proposal.requester_id, proposal.target_id):
        raise HTTPException(status_code=403, detail="Only a call participant can suggest another time")
    if proposal.status != ProposalStatus.RESCHEDULE_REQUESTED:
        raise HTTPException(status_code=409, detail="This invitation is not awaiting a revised time")
    require_public_ai_requests(db, 6)
    try:
        return AgentService(db, actor, reschedule_of_id=proposal.id).run(payload.message)
    except Exception as exc:
        log_failure(logger, "Call reschedule interaction failed")
        raise HTTPException(status_code=502, detail="The revised call time could not be prepared") from exc


@router.post("/call-proposals/{proposal_id}/cancel", response_model=CallProposalOut)
def cancel_call(proposal_id: uuid.UUID, actor: Member = Depends(member_dep), db: Session = Depends(get_db)):
    return cancel_confirmed_proposal(db, actor=actor, proposal_id=proposal_id)


@router.get("/notifications", response_model=list[NotificationOut])
def list_notifications(actor: Member = Depends(member_dep), db: Session = Depends(get_db)):
    return db.scalars(select(Notification).where(Notification.family_id == actor.family_id, Notification.member_id == actor.id).order_by(Notification.created_at.desc())).all()
