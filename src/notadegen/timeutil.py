"""Time handling: everything stored in UTC, local source times kept as evidence."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo


def local_to_utc(day: date, hhmm: str | None, tz: str) -> datetime | None:
    """Convert a local kickoff to UTC. Returns None when the time is unknown.

    Ambiguous or non-existent local times (DST changes) use ``fold=0``; kickoffs never fall in
    the 01:00-02:00 window in practice, and a test pins this behaviour.
    """
    if not hhmm:
        return None
    hour, minute = (int(x) for x in hhmm.strip().split(":"))
    local = datetime.combine(day, time(hour, minute), tzinfo=ZoneInfo(tz))
    return local.astimezone(UTC)


def utc_now() -> datetime:
    return datetime.now(UTC)


def require_utc(ts: datetime) -> datetime:
    if ts.tzinfo is None or ts.utcoffset() is None:
        raise ValueError("naive datetime: all timestamps must be timezone-aware UTC")
    return ts.astimezone(UTC)
