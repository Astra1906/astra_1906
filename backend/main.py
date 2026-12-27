import logging
import threading
import time
from collections import deque
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from urllib.parse import parse_qs, urlsplit

from backend.api.health import router as health_router
from backend.api.intent import router as intent_router
from backend.api.languages import router as languages_router
from backend.api.family import router as family_router
from backend.api.agent import router as agent_router
from backend.api.voice import router as voice_router
from backend.api.productivity import router as productivity_router
from backend.api.auth import router as auth_router
from backend.api.scheduling import router as scheduling_router
from backend.api.commitments import router as commitments_router
from backend.config import APP_ENV, AUTH_JWT_SECRET, DEMO_IDENTITY_ENABLED, FRONTEND_ORIGIN
from backend.config import DATABASE_URL
from backend.observability import log_failure

logging.basicConfig(level=logging.INFO)

_frontend_parts = urlsplit(FRONTEND_ORIGIN)
if FRONTEND_ORIGIN == "*" or _frontend_parts.scheme not in {"http", "https"} or not _frontend_parts.netloc or _frontend_parts.path not in {"", "/"} or _frontend_parts.query or _frontend_parts.fragment or _frontend_parts.username or _frontend_parts.password:
    raise RuntimeError("FRONTEND_ORIGIN must be one exact http(s) origin")
if APP_ENV == "production" and _frontend_parts.scheme != "https":
    raise RuntimeError("Production FRONTEND_ORIGIN must use HTTPS")
if APP_ENV == "production" and len(AUTH_JWT_SECRET.encode("utf-8")) < 32:
    raise RuntimeError("Production AUTH_JWT_SECRET must contain at least 32 bytes")
if APP_ENV == "production" and DEMO_IDENTITY_ENABLED:
    raise RuntimeError("DEMO_IDENTITY_ENABLED must be false in production; use isolated demo sessions")
if APP_ENV == "production":
    _db_parts = urlsplit(DATABASE_URL)
    _sslmode = parse_qs(_db_parts.query).get("sslmode", [""])[0].lower()
    if _db_parts.scheme not in {"postgresql+psycopg", "postgresql"} or _sslmode not in {"require", "verify-ca", "verify-full"}:
        raise RuntimeError("Production DATABASE_URL must be PostgreSQL with TLS enabled (sslmode=require or stronger)")

app = FastAPI(title="Dor API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type", *( ["X-Demo-Member-ID"] if APP_ENV == "development" and DEMO_IDENTITY_ENABLED else [])],
)


class WindowRateLimiter:
    """Bounded single-process request limiter for paid and session-creation routes."""
    def __init__(self):
        self._lock = threading.Lock()
        self._entries: dict[str, deque[float]] = {}

    def allow(self, key: str, limit: int, *, window_seconds: int = 60) -> bool:
        current = time.monotonic()
        cutoff = current - window_seconds
        with self._lock:
            if len(self._entries) >= 20_000 and key not in self._entries:
                self._entries = {item: values for item, values in self._entries.items() if values and values[-1] > cutoff}
                if len(self._entries) >= 20_000:
                    self._entries.pop(next(iter(self._entries)))
            bucket = self._entries.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                return False
            bucket.append(current)
            return True


rate_limiter = WindowRateLimiter()
_RATE_LIMITS = {
    "/api/v1/intent": 20,
    "/api/v1/voice": 4,
    "/api/v1/agent/interactions": 20,
    "/api/v1/agent/interactions/voice": 4,
    "/api/v1/briefings": 8,
    "/api/v1/briefings/audio": 3,
    "/api/v1/agent/proactive/evaluate": 3,
    "/api/v1/auth/login": 10,
    "/api/v1/auth/register": 6,
    "/api/v1/auth/families": 6,
    "/api/v1/auth/invitations": 12,
    "/api/v1/auth/invitations/redeem": 12,
    "/api/v1/demo/sessions": 8,
    "/api/v1/demo/sessions/switch": 30,
    "/api/v1/family/scheduling/interpret": 12,
}


@app.middleware("http")
async def limit_paid_resources(request: Request, call_next):
    path = request.url.path
    limit = _RATE_LIMITS.get(path)
    limiter_path = path
    if limit is None and path.startswith("/api/v1/agent/call-proposals/") and path.endswith("/reschedule"):
        limit = _RATE_LIMITS["/api/v1/agent/interactions"]
        limiter_path = "/api/v1/agent/call-proposals/{proposal_id}/reschedule"
    if limit is not None:
        client_ip = request.client.host if request.client else "unknown"
        if not rate_limiter.allow(f"{client_ip}:{limiter_path}", limit):
            return JSONResponse(status_code=429, content={"detail": "Request limit reached. Please wait and try again."}, headers={"Retry-After": "60"})
        if path in {"/api/v1/voice", "/api/v1/agent/interactions/voice"}:
            content_length = request.headers.get("content-length")
            if content_length and content_length.isdigit() and int(content_length) > 16 * 1024 * 1024:
                return JSONResponse(status_code=413, content={"detail": "Audio upload exceeds the 15 MiB limit"})
    return await call_next(request)


app.include_router(health_router)
app.include_router(auth_router)
app.include_router(intent_router)
app.include_router(voice_router)
app.include_router(languages_router)
app.include_router(family_router)
app.include_router(agent_router)
app.include_router(productivity_router)
app.include_router(scheduling_router)
app.include_router(commitments_router)


@app.exception_handler(Exception)
async def unexpected_exception(request: Request, exc: Exception):
    log_failure(logging.getLogger("backend.unhandled"), "Unhandled application error")
    return JSONResponse(status_code=500, content={"detail": "The request could not be completed."})
