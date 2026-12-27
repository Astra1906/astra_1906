"""Small deterministic parser for common explicit busy-time phrases.

It returns a reviewable draft only. It never persists a schedule.
"""
import re
import unicodedata
from datetime import date, time, timedelta

_NUMBERS = {
    "एक": "1", "दो": "2", "तीन": "3", "चार": "4", "पांच": "5", "पाँच": "5", "छह": "6", "सात": "7", "आठ": "8", "नौ": "9", "दस": "10", "ग्यारह": "11", "बारह": "12",
    "एक": "1", "दहा": "10", "अकरा": "11", "बारा": "12", "नऊ": "9", "आठ": "8", "सात": "7", "सहा": "6", "पाच": "5", "चार": "4", "तीन": "3", "दोन": "2", "एक": "1",
}
_TIME = r"(\d{1,2})(?::([0-5]\d))?\s*(am|pm|a\.m\.|p\.m\.)?"


def _minute(match: re.Match, *, end: bool = False) -> int:
    hour = int(match.group(1)); minute = int(match.group(2) or 0); suffix = (match.group(3) or "").replace(".", "")
    if suffix:
        hour = hour % 12 + (12 if suffix == "pm" else 0)
    elif end and hour < 12:
        hour += 12
    if hour > 23:
        raise ValueError
    return hour * 60 + minute


def parse_busy_request(message: str, *, today: date) -> dict | None:
    text = unicodedata.normalize("NFKC", message).casefold()
    for word, number in _NUMBERS.items():
        text = text.replace(word, number)
    weekdays = None
    if re.search(r"every\s+weekday|weekdays|दररोज|दर सोम|every\s+working\s+day", text):
        weekdays = [0, 1, 2, 3, 4]
    elif re.search(r"every\s+day|daily|रोज", text):
        weekdays = list(range(7))
    elif re.search(r"every\s+week|weekly", text):
        weekdays = [today.weekday()]
    if re.search(r"tomorrow|\bkal\b|उद्या", text):
        day = today + timedelta(days=1)
    elif re.search(r"today|\baaj\b|आज", text):
        day = today
    else:
        day = None
    # English, Roman Hindi and Hindi/Marathi connectors.
    match = re.search(r"(?:from\s+|से\s*|पासून\s*)?" + _TIME + r"\s*(?:to|till|until|se|से|ते)\s*" + _TIME + r"\s*(?:baje\s*)?(?:tak)?", text)
    if not match:
        return None
    try:
        if match.group(1) == match.group(4) and not match.group(3) and not match.group(6):
            return None
        start_minute = _minute(match, end=False)
        # The second time occupies groups 4–6.
        end_match = re.match(_TIME, text[match.start(4):])
        if end_match is None:
            return None
        end_minute = _minute(end_match, end=True)
    except ValueError:
        return None
    if start_minute == end_minute:
        return None
    start_time = time(start_minute // 60, start_minute % 60)
    end_time = time(end_minute % (24 * 60) // 60, end_minute % 60)
    return {
        "time_reference": message,
        "start_date": day.isoformat() if day else None,
        "start_time": start_time.isoformat(),
        "end_time": end_time.isoformat(),
        "recurrence_weekdays": weekdays,
        "all_day": False,
    }
