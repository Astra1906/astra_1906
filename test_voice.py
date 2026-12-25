import json
from backend.services.voice_service import VoiceService

service = VoiceService()

result = service.process(
    audio_path="samples/sample.m4a",
    language_code="hi-IN",
    speaker="simran_hi_conversation"
)

print("\nCOMPLETE RESULT:")

print(
    json.dumps(
        result,
        indent=2,
        ensure_ascii=False
    )
)