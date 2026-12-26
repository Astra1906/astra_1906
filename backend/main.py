import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api.health import router as health_router
from backend.api.intent import router as intent_router
from backend.api.languages import router as languages_router
from backend.api.family import router as family_router
from backend.api.agent import router as agent_router
from backend.api.voice import router as voice_router
from backend.api.productivity import router as productivity_router
from backend.config import FRONTEND_ORIGIN

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="GharConnect API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Content-Type", "X-Demo-Member-ID"],
)
app.include_router(health_router)
app.include_router(intent_router)
app.include_router(voice_router)
app.include_router(languages_router)
app.include_router(family_router)
app.include_router(agent_router)
app.include_router(productivity_router)
