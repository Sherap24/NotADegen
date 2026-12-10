from datetime import UTC, date, datetime

import pytest

from notadegen import ids
from notadegen.timeutil import local_to_utc, require_utc


def test_ids_are_deterministic_and_typed():
    a = ids.make_id("team", "synthetic-rovers")
    assert a == ids.make_id("team", "synthetic-rovers")
    assert a.startswith("team:")
    assert a != ids.make_id("player", "synthetic-rovers")


def test_unknown_entity_and_empty_key_rejected():
    with pytest.raises(ValueError):
        ids.make_id("referee", "x")
    with pytest.raises(ValueError):
        ids.make_id("team", "  ")


def test_slugify_strips_accents():
    assert ids.slugify("Dummy Atlético") == "dummy-atletico"


def test_local_to_utc_handles_bst_and_gmt():
    summer = local_to_utc(date(2030, 8, 16), "15:00", "Europe/London")
    winter = local_to_utc(date(2030, 12, 7), "15:00", "Europe/London")
    assert summer == datetime(2030, 8, 16, 14, 0, tzinfo=UTC)
    assert winter == datetime(2030, 12, 7, 15, 0, tzinfo=UTC)


def test_local_to_utc_unknown_time_is_none():
    assert local_to_utc(date(2030, 8, 16), None, "Europe/London") is None


def test_require_utc_rejects_naive():
    with pytest.raises(ValueError):
        require_utc(datetime(2030, 1, 1))
