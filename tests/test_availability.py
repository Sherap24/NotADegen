"""Retrospective vs prospective availability: legitimate history is usable, the future is not."""

from datetime import UTC, date, datetime, timedelta

import pytest

from notadegen.availability import (
    PROSPECTIVE_V1,
    RETRO_V1,
    assert_available,
    forecast_time_for,
)
from notadegen.snapshots import LookaheadError, Snapshot

TZ = "Europe/London"
DOWNLOADED_TODAY = Snapshot("a" * 64, "https://example.invalid/f",
                            datetime(2026, 12, 9, tzinfo=UTC), 1, "p")
KICKOFF = datetime(2015, 3, 14, 15, 0, tzinfo=UTC)


def test_retrospective_allows_history_downloaded_later():
    avail = RETRO_V1.result_available_at(KICKOFF, KICKOFF.date(), TZ)
    forecast = datetime(2015, 3, 20, tzinfo=UTC)
    assert RETRO_V1.record_usable(available_at=avail, forecast_time=forecast,
                                  snapshot=DOWNLOADED_TODAY)


def test_retrospective_rejects_result_not_yet_final():
    avail = RETRO_V1.result_available_at(KICKOFF, KICKOFF.date(), TZ)
    for during in (KICKOFF + timedelta(minutes=80), KICKOFF + timedelta(hours=2, minutes=59)):
        assert not RETRO_V1.record_usable(available_at=avail, forecast_time=during)
    after = KICKOFF + timedelta(hours=3, seconds=1)
    assert RETRO_V1.record_usable(available_at=avail, forecast_time=after)


def test_unknown_kickoff_is_available_only_after_the_local_day():
    avail = RETRO_V1.result_available_at(None, date(2015, 3, 14), TZ)
    assert avail == datetime(2015, 3, 15, 0, 30, tzinfo=UTC)  # GMT: before the clocks change
    late_evening = datetime(2015, 3, 14, 23, 0, tzinfo=UTC)
    assert not RETRO_V1.record_usable(available_at=avail, forecast_time=late_evening)


def test_prospective_requires_a_real_observation_before_the_forecast():
    avail = RETRO_V1.result_available_at(KICKOFF, KICKOFF.date(), TZ)
    forecast = datetime(2015, 3, 20, tzinfo=UTC)
    # The event is old, but we only held the file in 2026: not usable for a live 2015 forecast.
    assert not PROSPECTIVE_V1.record_usable(available_at=avail, forecast_time=forecast,
                                            snapshot=DOWNLOADED_TODAY)
    assert not PROSPECTIVE_V1.record_usable(available_at=avail, forecast_time=forecast)
    held = Snapshot("b" * 64, "u", datetime(2015, 3, 16, tzinfo=UTC), 1, "p")
    assert PROSPECTIVE_V1.record_usable(available_at=avail, forecast_time=forecast, snapshot=held)


def test_retrospective_policy_does_not_touch_observation_times():
    before = DOWNLOADED_TODAY.observed_at_utc
    RETRO_V1.record_usable(available_at=KICKOFF, forecast_time=KICKOFF + timedelta(days=9),
                           snapshot=DOWNLOADED_TODAY)
    assert DOWNLOADED_TODAY.observed_at_utc == before


def test_forecast_time_unknown_kickoff_is_conservative():
    t = forecast_time_for(None, date(2015, 8, 8), TZ, timedelta(hours=24))
    assert t == datetime(2015, 8, 6, 23, 0, tzinfo=UTC)  # 00:00 BST on 7 Aug
    t2 = forecast_time_for(datetime(2015, 8, 8, 11, 45, tzinfo=UTC), date(2015, 8, 8), TZ,
                           timedelta(hours=24))
    assert t2 == datetime(2015, 8, 7, 11, 45, tzinfo=UTC)


def test_assert_available_raises_on_future_rows():
    t = datetime(2020, 1, 1, tzinfo=UTC)
    assert_available([t - timedelta(seconds=1)], t)
    with pytest.raises(LookaheadError):
        assert_available([t - timedelta(days=1), t], t)


def test_naive_datetimes_rejected():
    with pytest.raises(ValueError):
        RETRO_V1.record_usable(available_at=datetime(2020, 1, 1),
                               forecast_time=datetime(2020, 2, 1, tzinfo=UTC))
