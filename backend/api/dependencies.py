from functools import lru_cache

from backend.services.intent_service import IntentService
from backend.services.voice_service import VoiceService


@lru_cache(maxsize=1)
def get_intent_service() -> IntentService:
    return IntentService()


@lru_cache(maxsize=1)
def get_voice_service() -> VoiceService:
    return VoiceService()
