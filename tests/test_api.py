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


def minimal_wav():
    import struct
    payload = b"\x00\x00"
    return b"RIFF" + (36 + len(payload)).to_bytes(4, "little") + b"WAVEfmt " + (16).to_bytes(4, "little") + struct.pack("<HHIIHH", 1, 1, 16000, 32000, 2, 16) + b"data" + len(payload).to_bytes(4, "little") + payload


def install_test_database():
    engine = create_engine("sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    def override_db():
        with sessions() as db:
            yield db
    app.dependency_overrides[get_db] = override_db
    return engine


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
    engine = install_test_database()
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
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_voice_returns_private_audio_and_cleans_files(tmp_path):
    engine = install_test_database()
    output_path = tmp_path / "generated.wav"
    fake_service = FakeVoiceService(output_path)
    app.dependency_overrides[get_voice_service] = lambda: fake_service
    app.dependency_overrides[member_dep] = lambda: object()
    from backend.main import rate_limiter
    rate_limiter._entries.clear()
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/voice", files={"file": ("clip.wav", minimal_wav(), "audio/wav")}, data={"language_code": "hi-IN", "speaker": "simran_hi_conversation"})
        assert response.status_code == 200
        assert base64.b64decode(response.json()["response_audio_base64"]) == b"mock-wav-audio"
        assert fake_service.called
        assert not output_path.exists()
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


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


def test_voice_accepts_browser_webm_opus_mime_and_extension(tmp_path):
    engine = install_test_database()
    output_path = tmp_path / "generated.wav"
    fake_service = FakeVoiceService(output_path)
    app.dependency_overrides[get_voice_service] = lambda: fake_service
    app.dependency_overrides[member_dep] = lambda: object()
    from backend.main import rate_limiter
    rate_limiter._entries.clear()
    browser_webm = b"\x1aE\xdf\xa3\x42\x86\x81\x01\x1f\x43\xb6\x75\x84\x81\x00\x00\xa3\x84\x81\x00\x00\x00"
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/voice", files={"file": ("dor-voice.webm", browser_webm, "audio/webm;codecs=opus")})
        assert response.status_code == 200
        assert fake_service.called
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_voice_rejects_mime_extension_mismatch_before_service_call(tmp_path):
    fake_service = FakeVoiceService(tmp_path / "generated.wav")
    app.dependency_overrides[get_voice_service] = lambda: fake_service
    app.dependency_overrides[member_dep] = lambda: object()
    from backend.main import rate_limiter
    rate_limiter._entries.clear()
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/voice", files={"file": ("dor-voice.wav", b"\x1aE\xdf\xa3\x42\x86\x81\x01", "audio/webm;codecs=opus")})
        assert response.status_code == 415
        assert not fake_service.called
    finally:
        app.dependency_overrides.clear()


def test_voice_rejects_corrupt_container_before_service_call(tmp_path):
    fake_service = FakeVoiceService(tmp_path / "generated.wav")
    app.dependency_overrides[get_voice_service] = lambda: fake_service
    app.dependency_overrides[member_dep] = lambda: object()
    from backend.main import rate_limiter
    rate_limiter._entries.clear()
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/voice", files={"file": ("dor-voice.webm", b"not a media container", "audio/webm;codecs=opus")})
        assert response.status_code == 400
        assert not fake_service.called
    finally:
        app.dependency_overrides.clear()


def test_voice_rejects_header_only_webm_without_audio_frames(tmp_path):
    fake_service = FakeVoiceService(tmp_path / "generated.wav")
    app.dependency_overrides[get_voice_service] = lambda: fake_service
    app.dependency_overrides[member_dep] = lambda: object()
    from backend.main import rate_limiter
    rate_limiter._entries.clear()
    empty_webm = b"\x1aE\xdf\xa3\x42\x86\x81\x01\x1f\x43\xb6\x75\x84\x81\x00\x00"
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/voice", files={"file": ("dor-voice.webm", empty_webm, "audio/webm;codecs=opus")})
        assert response.status_code == 400
        assert not fake_service.called
    finally:
        app.dependency_overrides.clear()


def test_voice_rejects_empty_recording_before_service_call(tmp_path):
    fake_service = FakeVoiceService(tmp_path / "generated.wav")
    app.dependency_overrides[get_voice_service] = lambda: fake_service
    app.dependency_overrides[member_dep] = lambda: object()
    from backend.main import rate_limiter
    rate_limiter._entries.clear()
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/voice", files={"file": ("dor-voice.webm", b"", "audio/webm;codecs=opus")})
        assert response.status_code == 400
        assert not fake_service.called
    finally:
        app.dependency_overrides.clear()


def test_safari_m4a_mime_and_extension_match():
    from backend.audio_formats import supported_audio_extension
    assert supported_audio_extension("dor-voice.m4a", "audio/mp4;codecs=mp4a.40.2") == ".m4a"
    assert supported_audio_extension("dor-voice.m4a", "audio/webm;codecs=opus") is None
