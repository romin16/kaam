"""Pure IST (Asia/Kolkata, fixed UTC+05:30) timestamp helpers."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
IST_OFFSET = timedelta(hours=5, minutes=30)


def now_ist() -> datetime:
    return datetime.now(tz=IST).replace(microsecond=0)


def now_ist_iso() -> str:
    return format_ist(now_ist())


def today_ist_date() -> str:
    return now_ist().strftime("%Y-%m-%d")


def format_ist(dt: datetime) -> str:
    if dt.tzinfo is None:
        raise ValueError("Naive datetime rejected; timezone-aware IST datetime required")
    return dt.astimezone(IST).replace(microsecond=0).isoformat()


def parse_ist_iso(value: str) -> datetime:
    raw = value.strip()
    if raw.endswith(("Z", "z")):
        raise ValueError("UTC 'Z' suffix rejected; expected explicit +05:30 IST offset")
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        raise ValueError("Naive timestamp rejected; expected explicit +05:30 IST offset")
    if dt.utcoffset() != IST_OFFSET:
        raise ValueError(f"Expected +05:30 IST offset, got {dt.utcoffset()}")
    return dt.replace(microsecond=0)


def to_ics_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        raise ValueError("Naive datetime cannot be converted to ICS UTC")
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
