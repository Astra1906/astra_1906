import os
from dotenv import load_dotenv

load_dotenv()

SARVAM_API_KEY = os.getenv("SARVAM_API_KEY")

SARVAM_LLM_MODEL = "sarvam-105b-conversations"

SARVAM_STT_MODEL = "saaras:v4"

SARVAM_TTS_MODEL = "bulbul:v4-flash"

FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173")
APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
AUTH_JWT_SECRET = os.getenv("AUTH_JWT_SECRET", "")
AUTH_TOKEN_TTL_MINUTES = int(os.getenv("AUTH_TOKEN_TTL_MINUTES", "60"))
def normalize_database_url(value: str) -> str:
    """Use psycopg 3 for standard Render/Neon PostgreSQL URLs."""
    if value.startswith("postgres://"):
        return "postgresql+psycopg://" + value[len("postgres://"):]
    if value.startswith("postgresql://"):
        return "postgresql+psycopg://" + value[len("postgresql://"):]
    return value


DATABASE_URL = normalize_database_url(os.getenv(
    "DATABASE_URL", "postgresql+psycopg://gharconnect:gharconnect_dev@localhost:5432/gharconnect"
))
MIGRATION_DATABASE_URL = normalize_database_url(os.getenv("MIGRATION_DATABASE_URL") or DATABASE_URL)
DEMO_IDENTITY_ENABLED = os.getenv("DEMO_IDENTITY_ENABLED", "false").lower() == "true"
DEMO_SESSIONS_ENABLED = os.getenv("DEMO_SESSIONS_ENABLED", "false").lower() == "true"
PUBLIC_REGISTRATION_ENABLED = os.getenv("PUBLIC_REGISTRATION_ENABLED", "false" if APP_ENV == "production" else "true").lower() == "true"
DEMO_SESSION_TTL_HOURS = int(os.getenv("DEMO_SESSION_TTL_HOURS", "4"))
MAX_ACTIVE_DEMO_SESSIONS = int(os.getenv("MAX_ACTIVE_DEMO_SESSIONS", "50"))
PUBLIC_DAILY_AI_REQUEST_BUDGET = int(os.getenv("PUBLIC_DAILY_AI_REQUEST_BUDGET", "250"))
FAMILY_TIMEZONE = os.getenv("FAMILY_TIMEZONE", "Asia/Kolkata")
PROACTIVE_EVALUATION_INTERVAL_SECONDS = int(os.getenv("PROACTIVE_EVALUATION_INTERVAL_SECONDS", "3600"))
SARVAM_PRISM_ENABLED = os.getenv("SARVAM_PRISM_ENABLED", "false").lower() == "true"
PROACTIVE_MAX_SUGGESTIONS_PER_MEMBER_DAILY = int(os.getenv("PROACTIVE_MAX_SUGGESTIONS_PER_MEMBER_DAILY", "2"))
PROACTIVE_DAILY_AI_REQUEST_BUDGET = int(os.getenv("PROACTIVE_DAILY_AI_REQUEST_BUDGET", "25"))

if not 1 <= AUTH_TOKEN_TTL_MINUTES <= 1440:
    raise ValueError("AUTH_TOKEN_TTL_MINUTES must be between 1 and 1440")
if not 1 <= DEMO_SESSION_TTL_HOURS <= 24:
    raise ValueError("DEMO_SESSION_TTL_HOURS must be between 1 and 24")
if not 1 <= MAX_ACTIVE_DEMO_SESSIONS <= 1000:
    raise ValueError("MAX_ACTIVE_DEMO_SESSIONS must be between 1 and 1000")
if not 1 <= PUBLIC_DAILY_AI_REQUEST_BUDGET <= 100000:
    raise ValueError("PUBLIC_DAILY_AI_REQUEST_BUDGET must be between 1 and 100000")
if not 1 <= PROACTIVE_MAX_SUGGESTIONS_PER_MEMBER_DAILY <= 20:
    raise ValueError("PROACTIVE_MAX_SUGGESTIONS_PER_MEMBER_DAILY must be between 1 and 20")
if not 0 <= PROACTIVE_DAILY_AI_REQUEST_BUDGET <= 10000:
    raise ValueError("PROACTIVE_DAILY_AI_REQUEST_BUDGET must be between 0 and 10000")


def _minutes(value: str) -> int:
    hour, minute = (int(part) for part in value.split(":"))
    if not 0 <= hour <= 24 or not 0 <= minute <= 59 or (hour == 24 and minute != 0):
        raise ValueError("Scheduling window must be HH:MM within a day")
    return hour * 60 + minute


FAMILY_TIME_WINDOWS = {
    "morning": (_minutes(os.getenv("SCHEDULING_MORNING_START", "06:00")), _minutes(os.getenv("SCHEDULING_MORNING_END", "12:00"))),
    "evening": (_minutes(os.getenv("SCHEDULING_EVENING_START", "17:00")), _minutes(os.getenv("SCHEDULING_EVENING_END", "21:00"))),
    "night": (_minutes(os.getenv("SCHEDULING_NIGHT_START", "20:00")), _minutes(os.getenv("SCHEDULING_NIGHT_END", "24:00"))),
}
if any(start >= end for start, end in FAMILY_TIME_WINDOWS.values()):
    raise ValueError("Scheduling window start must be before end")

