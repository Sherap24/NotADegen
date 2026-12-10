"""Unattended collection run (synthetic data; no network)."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from test_app import built, eval_report, write_data_dir  # noqa: F401  (fixtures)

pytest.importorskip("duckdb")


@pytest.fixture
def data(tmp_path, built, eval_report, monkeypatch):  # noqa: F811
    monkeypatch.delenv("FOOTBALL_DATA_ORG_API_KEY", raising=False)
    monkeypatch.delenv("NOTADEGEN_BACKUP_DIR", raising=False)
    monkeypatch.chdir(tmp_path)  # no .env here
    write_data_dir(tmp_path, built, eval_report)
    return tmp_path


NOW = datetime(2030, 11, 28, 11, 0, tzinfo=UTC)  # synthetic 2030/31, rounds 17-18 ahead


def test_run_without_key_logs_fetch_failure_and_still_collects(data, monkeypatch):
    from notadegen.ledger import Ledger
    from notadegen.scheduled import scheduled_run
    st = scheduled_run(data, now_fn=lambda: NOW)
    assert any("fetch failed" in e for e in st["errors"]) and not st["ok"]
    assert st["steps"]["collect"]["recorded"] > 0
    assert st["steps"]["ledger"]["ok"] and len(st["steps"]["backup"]) == 1
    rep = json.loads((data / "reports" / "last_run.json").read_text())
    assert rep["finished_at_utc"] and "fetch failed" in rep["errors"][0]
    assert "fetch failed" in (data / "logs" / "collect.log").read_text()
    assert not (data / "locks" / "scheduled_run.lock").exists()
    assert Ledger(data / "ledger" / "forecasts.jsonl").verify()[0]


def test_overlapping_run_is_skipped_and_stale_lock_taken_over(data):
    from notadegen.scheduled import scheduled_run
    lock = data / "locks" / "scheduled_run.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text(json.dumps({"pid": 1, "started_at_utc": NOW.isoformat()}))
    st = scheduled_run(data, fetch=False, now_fn=lambda: NOW + timedelta(minutes=5))
    assert "another run" in st["skipped"] and lock.exists()
    later = NOW + timedelta(hours=2)
    st2 = scheduled_run(data, fetch=False, now_fn=lambda: later)
    assert "skipped" not in st2 and not lock.exists()
    assert "stale run lock" in (data / "logs" / "collect.log").read_text()


def test_backup_refused_for_damaged_ledger_and_rotation(data, tmp_path):
    import logging

    from notadegen import scheduled
    led = data / "ledger" / "forecasts.jsonl"
    led.parent.mkdir(parents=True, exist_ok=True)
    led.write_text('{"broken": ')
    log = logging.getLogger("t")
    assert scheduled.backup_ledger(led, data, NOW, log) == []
    led.write_text("")
    extra = tmp_path / "onedrive"
    for i in range(scheduled.BACKUP_KEEP + 3):
        out = scheduled.backup_ledger(led, data, NOW + timedelta(minutes=i), log, str(extra))
        assert len(out) == 2
    assert len(list((data / "backups").glob("forecasts-*.jsonl"))) == scheduled.BACKUP_KEEP
    assert len(list(extra.glob("forecasts-*.jsonl"))) == scheduled.BACKUP_KEEP


def test_missing_database_reported(tmp_path):
    from notadegen.scheduled import scheduled_run
    st = scheduled_run(tmp_path, fetch=False, now_fn=lambda: NOW)
    assert not st["ok"] and "no database" in st["errors"][0]


def test_db_retry_on_lock_message():
    import logging

    from notadegen.scheduled import _with_db_retries
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise OSError("Could not set lock on file")
        return "ok"
    assert _with_db_retries(flaky, logging.getLogger("t"), sleep=lambda s: None) == "ok"
    with pytest.raises(ValueError):
        _with_db_retries(lambda: (_ for _ in ()).throw(ValueError("other")),
                         logging.getLogger("t"), sleep=lambda s: None)


def test_backup_refuses_a_ledger_that_shrank(data):
    import logging

    from notadegen import scheduled
    led = data / "ledger" / "forecasts.jsonl"
    led.parent.mkdir(parents=True, exist_ok=True)
    led.write_text("")
    log = logging.getLogger("t2")
    from notadegen.ledger import Ledger
    L = Ledger(led, clock=lambda: NOW)
    L.add_outcome(fixture_id="x", fthg=1, ftag=0, status="played",
                  observed_at_utc=NOW - timedelta(hours=1), snapshot_id=None, source="t",
                  kickoff_utc=NOW - timedelta(hours=4))
    assert len(scheduled.backup_ledger(led, data, NOW, log)) == 1
    led.write_text("")  # an empty ledger verifies, but it lost a record
    assert scheduled.backup_ledger(led, data, NOW + timedelta(hours=1), log) == []
    assert len(list((data / "backups").glob("forecasts-*.jsonl"))) == 1


def test_backup_keeps_one_copy_per_day(data):
    import logging

    from notadegen import scheduled
    led = data / "ledger" / "forecasts.jsonl"
    led.parent.mkdir(parents=True, exist_ok=True)
    led.write_text("")
    log = logging.getLogger("t3")
    for i in range(scheduled.BACKUP_KEEP + 10):
        scheduled.backup_ledger(led, data, NOW + timedelta(hours=12 * i), log)
    days = {p.name[10:18] for p in (data / "backups").glob("forecasts-*.jsonl")}
    assert len(days) == 20  # 40 runs over 20 days: every day keeps a copy


def test_blocked_competition_is_reported_separately(data):
    from notadegen.scheduled import scheduled_run
    st = scheduled_run(data, fetch=False, now_fn=lambda: NOW + timedelta(days=400))
    blocked = st.get("blocked_competitions", {})
    assert "PL" in blocked and blocked["PL"]  # stale inputs: every forecast abstains
