"""End-to-end language configurations; live tests are tracked separately."""

LANGUAGES = {
    "hi-IN": {"name": "Hindi", "speaker": "simran_hi_conversation"},
    "mr-IN": {"name": "Marathi", "speaker": "simran_hi_conversation"},
    "en-IN": {"name": "English (India)", "speaker": "simran_hi_conversation"},
    "bn-IN": {"name": "Bengali", "speaker": "simran_hi_conversation"},
    "gu-IN": {"name": "Gujarati", "speaker": "simran_hi_conversation"},
    "kn-IN": {"name": "Kannada", "speaker": "simran_hi_conversation"},
    "ml-IN": {"name": "Malayalam", "speaker": "simran_hi_conversation"},
    "od-IN": {"name": "Odia", "speaker": "simran_hi_conversation"},
    "pa-IN": {"name": "Punjabi", "speaker": "simran_hi_conversation"},
    "ta-IN": {"name": "Tamil", "speaker": "simran_hi_conversation"},
    "te-IN": {"name": "Telugu", "speaker": "simran_hi_conversation"},
}


def get_language(code: str):
    return LANGUAGES.get(code)
