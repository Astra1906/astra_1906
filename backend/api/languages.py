from fastapi import APIRouter
from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.db import get_db
from backend.languages import LANGUAGES
from backend.models import LanguageVerification

router = APIRouter(prefix="/api/v1", tags=["languages"])


@router.get("/languages")
async def languages(db: Session = Depends(get_db)) -> dict:
    try:
        verification = {row.language_code: row for row in db.scalars(select(LanguageVerification)).all()}
    except SQLAlchemyError:
        verification = {}
    return {
        "languages": [
            {
                "code": code,
                "name": config["name"],
                "configured": True,
                "tested_live": bool(
                    verification.get(code)
                    and verification[code].llm_tested_at
                    and verification[code].stt_tested_at
                    and verification[code].tts_tested_at
                ),
                "tested_components": {
                    "llm": bool(verification.get(code) and verification[code].llm_tested_at),
                    "stt": bool(verification.get(code) and verification[code].stt_tested_at),
                    "tts": bool(verification.get(code) and verification[code].tts_tested_at),
                },
                "stt_model": "saaras:v4",
                "tts_model": "bulbul:v4-flash",
                "speaker": config["speaker"],
            }
            for code, config in LANGUAGES.items()
        ]
    }
