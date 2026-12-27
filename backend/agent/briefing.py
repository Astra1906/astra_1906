import base64
import json
import logging
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.agent.tools import ReadMemoryArgs
from backend.languages import get_language
from backend.models import FamilyEvent, FamilyUpdate, Member, UpdateStatus
from backend.schemas.productivity import BriefingLine, BriefingReference, BriefingResult
from backend.services.llm_service import LLMService
from backend.services.tts_service import TTSService

logger = logging.getLogger(__name__)
from backend.observability import log_failure

BRIEFING_PROMPT = """Create a short personalised family briefing in the requested language. Use only supplied approved family updates and events. Return JSON with `lines` and `conversation_starters`; each item has `text` and `source_ids` containing one or more exact supplied UUIDs. Do not add other keys or IDs. Do not infer feelings, medical facts, or relationships. Conversation starters must be questions grounded in a cited update or event."""


class BriefingService:
    def __init__(self, db: Session, actor: Member, *, llm_service=None, tts_service=None, now: datetime | None = None):
        self.db = db
        self.actor = actor
        self.llm = llm_service or LLMService()
        self.tts = tts_service or TTSService()
        self.now = now or datetime.now(timezone.utc)

    def generate(self, *, language_code: str = "hi-IN", include_audio: bool = False) -> BriefingResult:
        language = get_language(language_code)
        if language is None:
            raise ValueError("Unsupported briefing language")
        updates = self.db.scalars(select(FamilyUpdate).where(
            FamilyUpdate.family_id == self.actor.family_id,
            FamilyUpdate.status == UpdateStatus.APPROVED,
        ).order_by(FamilyUpdate.created_at.desc()).limit(12)).all()
        events = self.db.scalars(select(FamilyEvent).where(
            FamilyEvent.family_id == self.actor.family_id,
            FamilyEvent.starts_at >= self.now - timedelta(days=7),
            FamilyEvent.starts_at <= self.now + timedelta(days=30),
        ).order_by(FamilyEvent.starts_at).limit(12)).all()
        sources: dict[str, dict] = {}
        references: list[BriefingReference] = []
        for update in updates:
            key = str(update.id)
            sources[key] = {"type": "update", "id": key, "content": update.content, "author_id": str(update.author_id)}
            references.append(BriefingReference(source_type="update", source_id=update.id, label=update.content[:160]))
        for event in events:
            key = str(event.id)
            sources[key] = {"type": "event", "id": key, "title": event.title, "starts_at": event.starts_at.isoformat()}
            references.append(BriefingReference(source_type="event", source_id=event.id, label=event.title))

        if not sources:
            lines = []
            starters = []
        else:
            prompt_input = {"member_name": self.actor.display_name, "response_language": language_code, "sources": list(sources.values())}
            try:
                raw = self.llm.generate(json.dumps(prompt_input, ensure_ascii=False), system_prompt=BRIEFING_PROMPT)
                data = json.loads(raw)
                allowed = set(sources)
                lines = [BriefingLine.model_validate(item) for item in data.get("lines", []) if item.get("source_ids") and all(str(source_id) in allowed for source_id in item["source_ids"])]
                starters = [BriefingLine.model_validate(item) for item in data.get("conversation_starters", []) if item.get("source_ids") and all(str(source_id) in allowed for source_id in item["source_ids"])]
            except Exception:
                log_failure(logger, "Briefing response validation failed; using source excerpts")
                lines = []
                starters = []
            if not lines:
                lines = [BriefingLine(text=source.get("content", source.get("title", ""))[:500], source_ids=[uuid.UUID(source_id)]) for source_id, source in sources.items()]
            if not starters:
                for source_id, source in sources.items():
                    subject = source.get("content", source.get("title", "family event"))[:100]
                    starters.append(BriefingLine(text=f"Would you like to ask a family member about {subject}?", source_ids=[uuid.UUID(source_id)]))
                    if len(starters) == 3:
                        break

        result = BriefingResult(member_id=self.actor.id, language_code=language_code, lines=lines, conversation_starters=starters, references=references)
        if include_audio:
            spoken_text = " ".join(line.text for line in result.lines)
            if spoken_text:
                output = tempfile.NamedTemporaryFile(prefix="gharconnect-briefing-", suffix=".wav", delete=False)
                output_path = output.name
                output.close()
                try:
                    self.tts.synthesize(spoken_text[:2500], output_path, language_code, language["speaker"])
                    result.audio_base64 = base64.b64encode(Path(output_path).read_bytes()).decode("ascii")
                    result.audio_mime_type = "audio/wav"
                finally:
                    Path(output_path).unlink(missing_ok=True)
        return result
