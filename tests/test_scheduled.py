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
    assert st["steps"]["collect"]["recorded"] == 0
    assert st["steps"]["collect"]["abstained"] > 0
    assert st["steps"]["ledger"]["ok"] and len(st["steps"]["backup"]) == 1
    rep = json.loads((data / "reports" / "last_run.json").read_text())
    assert rep["finished_at_utc"] and "fetch failed" in rep["errors"][0]
    assert "fetch failed" in (data / "logs" / "collect.log").read_text()
    from notadegen.locks import FileLock
    lock = FileLock.try_acquire(data / "locks" / "scheduled_run.lock")
    assert lock is not None  # released after the run
    lock.release()
    assert Ledger(data / "ledger" / "forecasts.jsonl").verify()[0]


def test_overlapping_run_is_skipped_however_long_it_takes(data):
    from notadegen.scheduled import acquire_run_lock, scheduled_run
    lock = acquire_run_lock(data, NOW)
    for later in (timedelta(minutes=5), timedelta(hours=2)):
        st = scheduled_run(data, fetch=False, now_fn=lambda t=NOW + later: t)
        assert "another run" in st["skipped"]
    lock.release()
    assert "skipped" not in scheduled_run(data, fetch=False, now_fn=lambda: NOW)


def test_lock_left_by_a_killed_run_does_not_stop_collection(data):
    import subprocess
    import sys

    from notadegen.scheduled import scheduled_run
    path = data / "locks" / "scheduled_run.lock"
    path.parent.mkdir(parents=True)
    code = ("import sys, time; from notadegen.locks import FileLock; "
            "held = FileLock.try_acquire(sys.argv[1]); print('held', flush=True); "
            "time.sleep(60)")
    proc = subprocess.Popen([sys.executable, "-c", code, str(path)], stdout=subprocess.PIPE,
                            text=True)
    try:
        assert proc.stdout.readline().strip() == "held"
        assert "another run" in scheduled_run(data, fetch=False, now_fn=lambda: NOW)["skipped"]
    finally:
        proc.kill()
        proc.wait()
        proc.stdout.close()
    assert path.exists()
    assert "skipped" not in scheduled_run(data, fetch=False, now_fn=lambda: NOW)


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


def _outcome(led, fixture_id):
    return led.add_outcome(fixture_id=fixture_id, fthg=1, ftag=0, status="played",
                           observed_at_utc=NOW - timedelta(hours=1), snapshot_id=None,
                           source="test", kickoff_utc=NOW - timedelta(hours=4))


@pytest.mark.parametrize("damage", ["missing", "truncated", "diverged"])
@pytest.mark.parametrize("external", [False, True])
def test_backup_evidence_blocks_scheduled_and_direct_appends(tmp_path, monkeypatch,
                                                             damage, external):
    import logging
    from pathlib import Path
    from types import SimpleNamespace

    from notadegen import scheduled
    from notadegen.cli import _ledger
    from notadegen.ledger import Ledger, LedgerError

    extra = tmp_path / "external"
    monkeypatch.delenv("NOTADEGEN_BACKUP_DIR", raising=False)
    if external:
        monkeypatch.setenv("NOTADEGEN_BACKUP_DIR", str(extra))
    path = tmp_path / "ledger" / "forecasts.jsonl"
    led = Ledger(path, clock=lambda: NOW)
    _outcome(led, "first")
    prefix = path.read_bytes()
    _outcome(led, "second")
    copies = scheduled.backup_ledger(path, tmp_path, NOW, logging.getLogger("test"),
                                     str(extra) if external else None)
    assert len(copies) == (2 if external else 1)
    if external:
        Path(copies[0]).unlink()
    if damage == "missing":
        path.unlink()
    elif damage == "truncated":
        path.write_bytes(prefix)
    else:
        other = Ledger(tmp_path / "other.jsonl", clock=lambda: NOW)
        _outcome(other, "different history")
        path.write_bytes(other.path.read_bytes())
    before = path.read_bytes() if path.exists() else None
    entered = []
    monkeypatch.setattr(scheduled, "_run_pl", lambda *args: entered.append(True))
    status = scheduled.scheduled_run(tmp_path, fetch=False, now_fn=lambda: NOW)
    assert not entered and not status["ok"] and status["errors"]
    with pytest.raises(LedgerError, match="backup"):
        direct = _ledger(SimpleNamespace(data_dir=str(tmp_path)))
        direct.clock = lambda: NOW
        _outcome(direct, "direct")
    assert (path.read_bytes() if path.exists() else None) == before


def test_all_backup_destinations_failing_fails_run(tmp_path, monkeypatch):
    from notadegen import scheduled

    monkeypatch.delenv("NOTADEGEN_BACKUP_DIR", raising=False)
    (tmp_path / "backups").write_text("destination is a file")
    monkeypatch.setattr(scheduled, "_run_pl", lambda data, led, *args: _outcome(led, "f"))
    status = scheduled.scheduled_run(tmp_path, competitions=("PL",), fetch=False,
                                     now_fn=lambda: NOW)
    assert status["steps"]["ledger"]["ok"]
    assert status["steps"]["backup"] == []
    assert not status["ok"] and status["errors"]


def test_corrupt_newest_backup_preserved_and_verified_copy_can_restore(tmp_path, monkeypatch):
    import logging
    from pathlib import Path

    from notadegen import scheduled
    from notadegen.ledger import Ledger, LedgerError

    monkeypatch.delenv("NOTADEGEN_BACKUP_DIR", raising=False)
    path = tmp_path / "ledger" / "forecasts.jsonl"
    led = Ledger(path, clock=lambda: NOW)
    _outcome(led, "first")
    log = logging.getLogger("test")
    good = Path(scheduled.backup_ledger(path, tmp_path, NOW, log)[0])
    corrupt = good.parent / "forecasts-20990101T000000Z-00000000.jsonl"
    corrupt.write_bytes(b"[]\n")
    path.unlink()
    with pytest.raises(LedgerError, match="backup"):
        _outcome(led, "blocked")

    stage = Ledger(tmp_path / "restore" / "ledger" / "forecasts.jsonl")
    stage.path.write_bytes(good.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert stage.verify()[0] and len(stage.records()) == 1
    path.write_bytes(b"[]\n")
    assert not led.verify()[0]
    staged_restore = path.with_suffix(".restore")
    staged_restore.write_bytes(stage.path.read_bytes())
    assert staged_restore.read_bytes() == stage.path.read_bytes()
    staged_restore.replace(path)
    assert Ledger(path).verify() == stage.verify()
    _outcome(led, "second")
    assert scheduled.backup_ledger(path, tmp_path, NOW + timedelta(hours=1), log)
    assert corrupt.read_bytes() == b"[]\n"


def test_any_failed_backup_destination_is_reported(tmp_path, monkeypatch):
    from notadegen import scheduled

    extra = tmp_path / "unavailable"
    extra.write_text("destination is a file")
    monkeypatch.setenv("NOTADEGEN_BACKUP_DIR", str(extra))
    monkeypatch.setattr(scheduled, "_run_pl", lambda data, led, *args: _outcome(led, "f"))
    status = scheduled.scheduled_run(tmp_path, competitions=("PL",), fetch=False,
                                     now_fn=lambda: NOW)
    assert len(status["steps"]["backup"]) == 1
    assert not status["ok"]
    assert "failed at 1 of 2" in status["errors"][0] and str(extra) in status["errors"][0]
    details = status["steps"]["backup_status"]
    assert details[str(tmp_path / "backups")]["ok"]
    assert not details[str(extra)]["ok"] and details[str(extra)]["error"]


def test_failed_run_lock_initialization_releases_it(tmp_path, monkeypatch):
    from notadegen import locks, scheduled

    def failed_write(_fd, _data):
        raise OSError("injected lock write failure")

    with monkeypatch.context() as patch:
        patch.setattr(locks.os, "write", failed_write)
        with pytest.raises(OSError, match="lock write"):
            scheduled.acquire_run_lock(tmp_path, NOW)
    scheduled.acquire_run_lock(tmp_path, NOW).release()
