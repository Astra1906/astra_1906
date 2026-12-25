from backend.services.stt_service import STTService

service = STTService()

transcript = service.transcribe(
    audio_path="samples/sample.m4a"
)

print("\nTRANSCRIPT:")
print(transcript)