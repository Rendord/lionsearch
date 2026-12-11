"""Shared time helpers (mirrored in the TypeScript server)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from lionsearch import LionSearchError

_DURATION = re.compile(r"^(\d+)([smhdw])$")
_UNIT = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
_ISO = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})"
    r"(?:T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,3}))?)?(Z|[+-]\d{2}:\d{2})?)?$"
)


def fmt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def parse_duration_seconds(text: str) -> int:
    m = _DURATION.match(text.strip())
    if not m:
        raise LionSearchError("invalid_args", f"duration {text!r} must look like 30m, 24h or 7d")
    return int(m.group(1)) * _UNIT[m.group(2)]


def parse_instant(text: str) -> datetime:
    """ISO-8601 date/datetime (naive = UTC) -> aware UTC datetime."""
    m = _ISO.match(text.strip())
    if not m:
        raise LionSearchError(
            "invalid_args", f"time {text!r} must be ISO-8601 (2026-01-31 or 2026-01-31T12:00:00Z)"
        )
    y, mo, d, hh, mi, ss, ms, tz = m.groups()
    try:
        dt = datetime(
            int(y),
            int(mo),
            int(d),
            int(hh or 0),
            int(mi or 0),
            int(ss or 0),
            int((ms or "0").ljust(3, "0")) * 1000,
            tzinfo=timezone.utc,
        )
    except ValueError as e:
        raise LionSearchError("invalid_args", f"time {text!r} is not a valid date") from e
    if tz and tz != "Z":
        sign = 1 if tz[0] == "+" else -1
        dt -= sign * timedelta(hours=int(tz[1:3]), minutes=int(tz[4:6]))
    return dt


def since_cutoff(text: str, now: datetime | None = None) -> str:
    """``since`` accepts a duration (24h) or an ISO instant; returns a stored-format timestamp."""
    text = text.strip()
    if _DURATION.match(text):
        base = now or datetime.now(timezone.utc)
        return fmt(base - timedelta(seconds=parse_duration_seconds(text)))
    return fmt(parse_instant(text))
