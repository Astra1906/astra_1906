import os
from dotenv import load_dotenv

load_dotenv()

SARVAM_API_KEY = os.getenv("SARVAM_API_KEY")

SARVAM_LLM_MODEL = "sarvam-105b-conversations"

if not SARVAM_API_KEY:
    raise RuntimeError("SARVAM_API_KEY is missing")