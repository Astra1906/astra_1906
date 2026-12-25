import base64
from pathlib import Path
from sarvamai import SarvamAI

from backend.config import SARVAM_API_KEY, SARVAM_TTS_MODEL


class TTSService:
    def __init__(self):
        self.client = SarvamAI(api_subscription_key=SARVAM_API_KEY)

    def synthesize(
        self,
        text: str,
        output_path: str,
        language_code: str = "hi-IN",
        speaker: str = "simran_hi_conversation",
    ) -> str:

        if not text.strip():
            raise ValueError("Text cannot be empty")

        response = self.client.text_to_speech.convert(
            text=text,
            language_code=language_code,
            model=SARVAM_TTS_MODEL,
            speaker=speaker,
            pace=1.0,
            output_audio_codec="wav",
        )

        if not response.audios:
            raise RuntimeError("No audio received from Sarvam")

        audio_bytes = base64.b64decode(response.audios[0])

        path = Path(output_path)

        path.parent.mkdir(parents=True, exist_ok=True)

        path.write_bytes(audio_bytes)

        return str(path)
