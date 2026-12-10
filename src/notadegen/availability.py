"""Data availability policies: what a forecast made at time ``t`` is allowed to know.

Two modes, never mixed silently:

``prospective``
    Live forecasting. A record is usable only if (a) the raw snapshot that contains it was
    actually *observed* (retrieved by us) strictly before ``t`` and (b) the event it describes was
    complete and published before ``t``. Observation times are real retrieval times, never
    back-dated.

``retrospective``
    Historical backtesting with files downloaded today. The snapshot's observation time is after
    every simulated forecast time, so rule (a) cannot hold. Instead a record is usable if the
    *event* it describes would have been complete and published before ``t`` under explicit,
    conservative assumptions (below). The snapshot keeps its real observation time; we never
    fabricate a historical one. Every retrospective output is labelled as such.

Assumptions of the retrospective rule (``RETRO_V1``), documented in docs/availability.md:

* A match with a known kickoff is complete ``match_window`` (2h30: 90 minutes, half-time,
  stoppage, and a margin; EPL league matches have no extra time) after kickoff, and its result is
  published ``publication_delay`` (30 minutes) later.
* A match with an unknown kickoff time is treated as available only at the end of its local
  calendar day plus the publication delay.
* Results are the source's *current* values. Later revisions (corrections, awarded matches) are
  not reconstructible from today's files; this is a stated limitation, not hidden.
* A fixture's own result is never usable for its own forecast: forecast times are always before
  kickoff (``forecast_time_for``).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from notadegen.snapshots import LookaheadError, Snapshot
from notadegen.timeutil import require_utc

Mode = Literal["prospective", "retrospective"]


@dataclass(frozen=True)
class AvailabilityPolicy:
    name: str
    mode: Mode
    match_window: timedelta = timedelta(hours=2, minutes=30)
    publication_delay: timedelta = timedelta(minutes=30)

    def result_available_at(
        self, kickoff_utc: datetime | None, kickoff_date_local: date, tz: str
    ) -> datetime:
        """Earliest time a match result may be used under this policy."""
        if kickoff_utc is not None:
            return require_utc(kickoff_utc) + self.match_window + self.publication_delay
        next_midnight = datetime.combine(kickoff_date_local + timedelta(days=1), time(0),
                                         tzinfo=ZoneInfo(tz))
        return next_midnight.astimezone(UTC) + self.publication_delay

    def record_usable(
        self,
        *,
        available_at: datetime,
        forecast_time: datetime,
        snapshot: Snapshot | None = None,
    ) -> bool:
        t = require_utc(forecast_time)
        if not require_utc(available_at) < t:
            return False
        if self.mode == "prospective":
            if snapshot is None:
                return False  # prospective use needs proof we held the data
            return snapshot.observed_at_utc < t
        return True


RETRO_V1 = AvailabilityPolicy(name="retrospective_v1", mode="retrospective")
PROSPECTIVE_V1 = AvailabilityPolicy(name="prospective_v1", mode="prospective")


def forecast_time_for(
    kickoff_utc: datetime | None, kickoff_date_local: date, tz: str, horizon: timedelta
) -> datetime:
    """Information cut-off for a forecast ``horizon`` before kickoff.

    Unknown kickoff time: measured from the start of the local match day, which is earlier than
    any possible kickoff, so the cut-off can only be more conservative.
    """
    if kickoff_utc is not None:
        return require_utc(kickoff_utc) - horizon
    day_start = datetime.combine(kickoff_date_local, time(0), tzinfo=ZoneInfo(tz))
    return day_start.astimezone(UTC) - horizon


def assert_available(
    available_at: Iterable[datetime], forecast_time: datetime, *, what: str = "training rows"
) -> None:
    """Raise if any input became available at or after the forecast cut-off."""
    t = require_utc(forecast_time)
    late = [a for a in available_at if not require_utc(a) < t]
    if late:
        raise LookaheadError(
            f"{len(late)} {what} available at or after forecast time {t.isoformat()} "
            f"(latest {max(late).isoformat()})"
        )
