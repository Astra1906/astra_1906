from datetime import date, time

from backend.services.busy_parser import parse_busy_request


def test_english_tomorrow_busy_range_is_structured():
    result = parse_busy_request("I am busy tomorrow from 2 PM to 4 PM.", today=date(2026, 12, 26))
    assert result is not None
    assert result["start_date"] == "2026-12-27"
    assert result["start_time"] == time(14).isoformat()
    assert result["end_time"] == time(16).isoformat()
    assert result["recurrence_weekdays"] is None


def test_weekday_recurring_and_hindi_marathi_examples():
    recurring = parse_busy_request("I have college every weekday from 9 AM to 4 PM", today=date(2026, 12, 26))
    assert recurring and recurring["recurrence_weekdays"] == [0, 1, 2, 3, 4]
    assert recurring["start_time"] == "09:00:00" and recurring["end_time"] == "16:00:00"
    hindi = parse_busy_request("Kal meri class 10 se 4 baje tak hai", today=date(2026, 12, 26))
    assert hindi and hindi["start_date"] == "2026-12-27"
    assert hindi["start_time"] == "10:00:00" and hindi["end_time"] == "16:00:00"
    marathi = parse_busy_request("उद्या सकाळी नऊ ते बारा मी व्यस्त आहे", today=date(2026, 12, 26))
    assert marathi and marathi["start_date"] == "2026-12-27"
    assert marathi["start_time"] == "09:00:00" and marathi["end_time"] == "12:00:00"


def test_ambiguous_or_missing_time_is_not_invented():
    assert parse_busy_request("Tomorrow I am busy", today=date(2026, 12, 26)) is None
    assert parse_busy_request("I am busy from 9 to 9", today=date(2026, 12, 26)) is None
