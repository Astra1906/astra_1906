from pathlib import Path
from sarvamai import SarvamAI

from backend.config import (
    SARVAM_API_KEY,
    SARVAM_STT_MODEL
)


class STTService:

    def __init__(self):
        self.client = SarvamAI(
            api_subscription_key=SARVAM_API_KEY
        )

    def transcribe(
        self,
        audio_path: str,
        language_code: str = "unknown"
    ) -> str:

        path = Path(audio_path)

        if not path.is_file():
            raise FileNotFoundError(
                f"Audio file not found: {audio_path}"
            )

        with path.open("rb") as audio:

            response = self.client.speech_to_text.transcribe(
                file=audio,
                model=SARVAM_STT_MODEL,
                language_code=language_code,
                mode="codemix"
            )

        transcript = response.transcript

        if not transcript or not transcript.strip():
            raise RuntimeError("Empty transcription received")

        return transcript.strip()