import base64
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.api.dependencies import get_intent_service, get_voice_service
from backend.api.family import member_dep
from backend.db import Base, get_db
from backend.main import app


class FakeIntentService:
    def extract(self, message):
        from backend.schemas.intent import IntentResult
        return IntentResult(intents=["unknown"])


class FakeVoiceService:
    def __init__(self, output_path):
        self.output_path = output_path
        self.called = False

    def process(self, audio_path, language_code, speaker):
        self.called = True
        assert Path(audio_path).is_file()
        Path(self.output_path).write_bytes(b"mock-wav-audio")
        return {
            "transcript": "Namaste",
            "extracted_information": {"intents": ["unknown"], "events": [], "call_requests": [], "availability": []},
            "response_text": "Namaste",
            "response_audio": str(self.output_path),
        }


def test_health_and_languages():
    engine = create_engine("sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    def override_db():
        with sessions() as db:
            yield db
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            assert client.get("/health").json() == {"status": "ok"}
            languages = client.get("/api/v1/languages").json()["languages"]
            assert len(languages) == 11
            hindi, marathi = languages[:2]
            assert hindi["code"] == "hi-IN" and hindi["configured"] and not hindi["tested_live"]
            assert marathi["code"] == "mr-IN" and marathi["configured"] and not marathi["tested_live"]
            assert hindi["tested_components"] == {"llm": False, "stt": False, "tts": False}
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_intent_uses_service_override():
    app.dependency_overrides[get_intent_service] = lambda: FakeIntentService()
    app.dependency_overrides[member_dep] = lambda: object()
    from backend.main import rate_limiter
    rate_limiter._entries.clear()
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/intent", json={"message": "hello"})
        assert response.status_code == 200
        assert response.json()["intents"] == ["unknown"]
    finally:
        app.dependency_overrides.clear()


def test_voice_returns_private_audio_and_cleans_files(tmp_path):
    output_path = tmp_path / "generated.wav"
    fake_service = FakeVoiceService(output_path)
    app.dependency_overrides[get_voice_service] = lambda: fake_service
    app.dependency_overrides[member_dep] = lambda: object()
    from backend.main import rate_limiter
    rate_limiter._entries.clear()
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/voice", files={"file": ("clip.wav", b"fake-audio", "audio/wav")}, data={"language_code": "hi-IN", "speaker": "simran_hi_conversation"})
        assert response.status_code == 200
        assert base64.b64decode(response.json()["response_audio_base64"]) == b"mock-wav-audio"
        assert fake_service.called
        assert not output_path.exists()
    finally:
        app.dependency_overrides.clear()


def test_voice_rejects_unsupported_audio():
    app.dependency_overrides[member_dep] = lambda: object()
    from backend.main import rate_limiter
    rate_limiter._entries.clear()
    with TestClient(app) as client:
        response = client.post("/api/v1/voice", files={"file": ("clip.txt", b"text", "text/plain")})
    assert response.status_code == 415
    app.dependency_overrides.clear()


def test_voice_enforces_size_limit(tmp_path):
    app.dependency_overrides[get_voice_service] = lambda: FakeVoiceService(tmp_path / "generated.wav")
    app.dependency_overrides[member_dep] = lambda: object()
    from backend.main import rate_limiter
    rate_limiter._entries.clear()
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/voice", files={"file": ("clip.wav", b"x" * (15 * 1024 * 1024 + 1), "audio/wav")})
        assert response.status_code == 413
    finally:
        app.dependency_overrides.clear()
