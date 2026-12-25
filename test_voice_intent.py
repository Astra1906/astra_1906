from backend.services.stt_service import STTService
from backend.services.intent_service import IntentService

stt = STTService()
intent_service = IntentService()

# Step 1: Convert audio into text
transcript = stt.transcribe(
    audio_path="samples/sample.m4a"
)

print("\nTRANSCRIPT:")
print(transcript)

# Step 2: Extract structured information
result = intent_service.extract(transcript)

print("\nEXTRACTED INFORMATION:")
print(result.model_dump_json(indent=2))