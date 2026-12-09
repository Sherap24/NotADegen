from datetime import timedelta

import pytest

from notadegen.snapshots import LookaheadError, assert_no_lookahead, available_as_of


def test_save_is_content_addressed_and_immutable(store, t0):
    s = store.save(b"abc", "https://example.invalid/a.csv", t0, is_synthetic=True)
    path = store.root / s.raw_path
    assert s.snapshot_id == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert not (path.stat().st_mode & 0o222), "raw file must be read-only"
    assert store.read(s) == b"abc"


def test_manifest_round_trips_times(store, t0):
    s = store.save(b"x", "https://example.invalid/x", t0, published_at_utc=t0 - timedelta(days=1),
                   event_time_utc=t0 + timedelta(days=2), is_synthetic=True)
    (back,) = store.list()
    assert back == s


def test_tampered_snapshot_fails_hash_check(store, t0):
    s = store.save(b"abc", "https://example.invalid/a", t0, is_synthetic=True)
    path = store.root / s.raw_path
    path.chmod(0o644)
    path.write_bytes(b"abd")
    with pytest.raises(RuntimeError):
        store.read(s)


def test_as_of_excludes_data_observed_at_or_after_forecast_time(store, t0):
    early = store.save(b"1", "https://example.invalid/1", t0, is_synthetic=True)
    same = store.save(b"2", "https://example.invalid/2", t0 + timedelta(hours=1), is_synthetic=True)
    late = store.save(b"3", "https://example.invalid/3", t0 + timedelta(hours=2), is_synthetic=True)
    cutoff = t0 + timedelta(hours=1)
    assert available_as_of([early, same, late], cutoff) == [early]
    assert_no_lookahead([early], cutoff)
    with pytest.raises(LookaheadError):
        assert_no_lookahead([early, same], cutoff)


def test_publication_time_alone_does_not_make_data_available(store, t0):
    # Published before the forecast but only observed after it: not usable.
    s = store.save(b"n", "https://example.invalid/n", t0 + timedelta(hours=3),
                   published_at_utc=t0 - timedelta(hours=5), is_synthetic=True)
    assert available_as_of([s], t0) == []
