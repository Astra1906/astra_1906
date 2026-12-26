import os
from dotenv import load_dotenv

load_dotenv()

SARVAM_API_KEY = os.getenv("SARVAM_API_KEY")

SARVAM_LLM_MODEL = "sarvam-105b-conversations"

SARVAM_STT_MODEL = "saaras:v4"

SARVAM_TTS_MODEL = "bulbul:v4-flash"

FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173")
DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql+psycopg://gharconnect:gharconnect_dev@localhost:5432/gharconnect"
)
DEMO_IDENTITY_ENABLED = os.getenv("DEMO_IDENTITY_ENABLED", "false").lower() == "true"
FAMILY_TIMEZONE = os.getenv("FAMILY_TIMEZONE", "Asia/Kolkata")
PROACTIVE_EVALUATION_INTERVAL_SECONDS = int(os.getenv("PROACTIVE_EVALUATION_INTERVAL_SECONDS", "3600"))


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

