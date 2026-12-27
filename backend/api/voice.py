import base64
import logging
import os
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from backend.audio_formats import ALLOWED_AUDIO_TYPES, ALLOWED_EXTENSIONS, has_audio_container_signature, read_audio_header, supported_audio_extension
from backend.api.dependencies import get_voice_service
from backend.languages import get_language
from backend.services.voice_service import VoiceService
from backend.api.family import member_dep
from backend.models import Member
from backend.db import get_db
from backend.public_ai_budget import require_public_ai_requests
from backend.observability import log_failure

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["voice"])

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
CHUNK_SIZE = 1024 * 1024


class VoiceResponse(BaseModel):
    transcript: str
    extracted_information: dict
    response_text: str
    response_audio_base64: str
    response_audio_mime_type: str = "audio/wav"


@router.post("/voice", response_model=VoiceResponse)
async def process_voice(
    file: UploadFile = File(...),
    language_code: str = Form("hi-IN"),
    speaker: str | None = Form(None),
    actor: Member = Depends(member_dep),
    service: VoiceService = Depends(get_voice_service),
    db: Session = Depends(get_db),
) -> VoiceResponse:
    extension = supported_audio_extension(file.filename, file.content_type)
    if extension is None:
        await file.close()
        raise HTTPException(status_code=415, detail="Unsupported audio format")
    language = get_language(language_code)
    selected_speaker = speaker or (language["speaker"] if language else None)
    if language is None or selected_speaker != language["speaker"]:
        await file.close()
        raise HTTPException(status_code=422, detail="Unsupported language or speaker configuration")

    input_path: str | None = None
    output_path: str | None = None
    try:
        handle = tempfile.NamedTemporaryFile(prefix="gharconnect-upload-", suffix=extension, delete=False)
        input_path = handle.name
        size = 0
        with handle:
            while chunk := await file.read(CHUNK_SIZE):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="Audio upload exceeds the 15 MiB limit")
                handle.write(chunk)
        if size == 0:
            raise HTTPException(status_code=400, detail="Audio upload is empty")
        header = await run_in_threadpool(read_audio_header, input_path)
        if not has_audio_container_signature(extension, header):
            raise HTTPException(status_code=400, detail="Audio recording is unreadable. Please record it again.")

        require_public_ai_requests(db, 4)
        result = await run_in_threadpool(service.process, input_path, language_code, selected_speaker)
        output_path = result.get("response_audio")
        audio_bytes = await run_in_threadpool(Path(output_path).read_bytes)
        return VoiceResponse(
            transcript=result["transcript"],
            extracted_information=result["extracted_information"],
            response_text=result["response_text"],
            response_audio_base64=base64.b64encode(audio_bytes).decode("ascii"),
        )
    except HTTPException:
        raise
    except Exception as exc:
        log_failure(logger, "Voice processing failed")
        raise HTTPException(status_code=502, detail="Voice service is temporarily unavailable") from exc
    finally:
        await file.close()
        for path in (input_path, output_path):
            if path:
                try:
                    os.unlink(path)
                except FileNotFoundError:
                    pass
                except OSError:
                    logger.warning("Could not remove temporary voice file")
