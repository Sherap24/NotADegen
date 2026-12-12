"""One unattended collection run, for Windows Task Scheduler (or cron).

``notadegen scheduled-run`` does, in order, and never lets one failed step hide the others:

1. Take a run lock (``data/locks/scheduled_run.lock``) so overlapping runs exit at once instead of
   queueing. Verify the ledger and backup continuity before collection.
2. Refresh football-data.org (matches + standings, 2 requests) with the client's own retries.
   A network or API failure is logged; collection still runs on the snapshots already held,
   and the freshness rules then decide whether forecasts abstain.
3. Append outcomes and forecasts to the ledger (``collect``). DuckDB is only read, read-only,
   with retries if another process is writing (for example a manual ``ingest``).
4. Verify the ledger chain and back it up: a dated copy under ``data/backups/`` (keeps the last
   ``BACKUP_KEEP``) and, if ``NOTADEGEN_BACKUP_DIR`` is set (for example a OneDrive folder), a
   second copy there. A backup is refused if the ledger fails verification, so a damaged file
   never overwrites good copies.
5. Write ``data/reports/last_run.json`` (status, timings, counts, errors) for the dashboard, and
   append to a size-rotated log ``data/logs/collect.log``.

The computer does not need to stay awake: each run is independent. A run after a sleep simply
records forecasts in whatever horizon bucket each fixture is now in, with its true lead time;
missed buckets stay missing and are visible in the ledger counts.
"""

from __future__ import annotations

import json
import logging
import os
import time
import traceback
from datetime import UTC, datetime, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path
from tempfile import NamedTemporaryFile

from notadegen.ledger import Ledger, LedgerError

BACKUP_KEEP = 30
BACKUP_DAILY_DAYS = 90
DB_RETRIES = 5


class RunLocked(RuntimeError):
    pass


def _logger(data_dir: Path) -> logging.Logger:
    log_dir = data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger(f"notadegen.scheduled.{data_dir.resolve()}")
    log.setLevel(logging.INFO)
    log.propagate = False
    if not any(isinstance(h, RotatingFileHandler) for h in log.handlers):
        h = RotatingFileHandler(log_dir / "collect.log", maxBytes=2_000_000, backupCount=5,
                                encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(h)
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        log.addHandler(sh)
    return log


def acquire_run_lock(data_dir: Path, now: datetime) -> Path:
    lock = data_dir / "locks" / "scheduled_run.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise RunLocked(f"another run holds {lock}; see prospective recovery") from None
    try:
        try:
            info = json.dumps({"pid": os.getpid(), "started_at_utc": now.isoformat()}).encode()
            if os.write(fd, info) != len(info):
                raise OSError("short run lock write")
        finally:
            os.close(fd)
    except BaseException:
        lock.unlink(missing_ok=True)
        raise
    return lock


def _prune(d: Path, now: datetime, invalid: set[Path], published: Path) -> None:
    """Keep the newest ``BACKUP_KEEP`` copies plus the newest copy of each of the last
    ``BACKUP_DAILY_DAYS`` days, so an hourly schedule cannot rotate away last month's state."""
    files = sorted(set(d.glob("forecasts-*.jsonl")) - invalid)
    keep = set(files[-BACKUP_KEEP:])
    by_day: dict[str, Path] = {}
    for f in files:
        by_day[f.name[10:18]] = f  # forecasts-YYYYMMDD...; sorted, so the newest wins
    cutoff = f"{now - timedelta(days=BACKUP_DAILY_DAYS):%Y%m%d}"
    keep |= {f for day, f in by_day.items() if day >= cutoff}
    for f in files:
        if f not in keep and f != published:
            f.unlink(missing_ok=True)


def backup_ledger(ledger_path: Path | Ledger, data_dir: Path, now: datetime,
                  log: logging.Logger,
                  extra_dir: str | None = None, *, details: dict | None = None) -> list[str]:
    """Publish verified copies while holding the same lock as collection and direct appends."""
    led = ledger_path if isinstance(ledger_path, Ledger) else Ledger(ledger_path)
    targets = [data_dir / "backups"] + ([Path(extra_dir)] if extra_dir else [])
    results = details if details is not None else {}
    out = []
    try:
        with led._locked():
            head, invalid = led._verify_for_write(targets)
            if not led.path.exists():
                results.update((str(d), {"ok": None, "skipped": "no ledger yet"}) for d in targets)
                return []
            data = led.path.read_bytes()
            name = f"forecasts-{now:%Y%m%dT%H%M%SZ}-{head[:8]}.jsonl"
            for d in dict.fromkeys(targets):
                result = results[str(d)] = {"ok": False}
                try:
                    d.mkdir(parents=True, exist_ok=True)
                    dest = d / name
                    if dest.exists():
                        if dest.read_bytes() != data:
                            raise OSError(f"backup already exists with different contents: {dest}")
                    else:
                        tmp = None
                        try:
                            with NamedTemporaryFile(dir=d, prefix=name, suffix=".tmp",
                                                    delete=False) as stream:
                                tmp = Path(stream.name)
                                stream.write(data)
                                stream.flush()
                                os.fsync(stream.fileno())
                            if tmp.read_bytes() != data:
                                raise OSError("copy does not match the ledger")
                            os.replace(tmp, dest)
                        finally:
                            if tmp is not None:
                                tmp.unlink(missing_ok=True)
                    out.append(str(dest))
                    result.update(ok=True, path=str(dest))
                    _prune(d, now, invalid, dest)
                except OSError as exc:
                    if result["ok"]:
                        result["prune_error"] = str(exc)
                        log.error("backup rotation in %s failed: %s", d, exc)
                    else:
                        result["error"] = str(exc)
                        log.error("backup to %s failed: %s", d, exc)
            for path in sorted(invalid):
                log.warning("backup failed verification and was preserved: %s", path)
    except (LedgerError, OSError) as exc:
        for d in targets:
            results.setdefault(str(d), {"ok": False, "error": str(exc)})
        log.error("backup skipped: %s", exc)
    return out


def _with_db_retries(fn, log: logging.Logger, sleep=time.sleep):
    last = None
    for i in range(DB_RETRIES):
        try:
            return fn()
        except Exception as exc:  # duckdb.IOException when a writer holds the lock
            if "lock" not in str(exc).lower():
                raise
            last = exc
            log.warning("database busy (%s); retry %d/%d", exc, i + 1, DB_RETRIES)
            sleep(5 * (i + 1))
    raise RuntimeError(f"database stayed locked: {last}")


def scheduled_run(data_dir: Path, *, competitions: tuple[str, ...] = ("PL", "CL"),
                  fetch: bool = True, now_fn=lambda: datetime.now(UTC)) -> dict:
    """One unattended run over ``competitions`` (Premier League first). Each competition runs in
    its own error boundary: a Champions League failure never stops the Premier League part, and
    the reverse. The Champions League is skipped (not an error) until ``cl-ingest`` has run.
    ``status["steps"]`` keeps the Premier League view (fetch, collect) plus the shared ledger
    verification and backup; ``status["competitions"]`` holds every competition's steps."""
    data_dir = Path(data_dir)
    log = _logger(data_dir)
    started = now_fn()
    status = {"started_at_utc": started.isoformat(), "steps": {}, "competitions": {},
              "errors": [], "ok": False}
    try:
        lock = acquire_run_lock(data_dir, started)
    except RunLocked as exc:
        log.info("skipped: %s", exc)
        return {**status, "skipped": str(exc)}
    try:
        led = Ledger(data_dir / "ledger" / "forecasts.jsonl", clock=now_fn)
        with led._locked():
            led._verify_for_write(led._backup_dirs())
        for comp in competitions:
            steps: dict = {}
            status["competitions"][comp] = steps
            try:
                if comp == "PL":
                    _run_pl(data_dir, led, steps, status, fetch, now_fn, log)
                elif comp == "CL":
                    _run_cl(data_dir, led, steps, status, fetch, now_fn, log)
                else:
                    raise ValueError(f"unknown competition {comp}")
            except Exception as exc:  # noqa: BLE001 - one competition never stops another
                status["errors"].append(f"{comp}: {type(exc).__name__}: {exc}"
                                        if comp != "PL" else f"{type(exc).__name__}: {exc}")
                steps["error"] = str(exc)
                log.error("%s run failed: %s\n%s", comp, exc, traceback.format_exc())
        if "PL" in status["competitions"]:
            status["steps"].update({k: v for k, v in status["competitions"]["PL"].items()
                                    if k in ("fetch", "collect")})
        ok, msg, head = led.verify()
        status["steps"]["ledger"] = {"ok": ok, "message": msg, "head": head,
                                     "records": len(led.records()) if ok else None}
        backup_status: dict = {}
        copies = backup_ledger(led, data_dir, now_fn(), log,
                               os.environ.get("NOTADEGEN_BACKUP_DIR"), details=backup_status)
        status["steps"]["backup"] = copies
        status["steps"]["backup_status"] = backup_status
        if not copies and any(result["ok"] is False for result in backup_status.values()):
            message = "ledger backup failed at all destinations"
            status["errors"].append(message)
            log.error(message)
        status["ok"] = ok and not status["errors"]
        # The run can succeed while a competition's inputs are inadequate (every forecast
        # abstains): report that separately so "ok" is never read as "inputs healthy".
        status["blocked_competitions"] = {
            c: st["collect"]["abstain_reasons"] for c, st in status["competitions"].items()
            if isinstance(st.get("collect"), dict) and not st["collect"].get("inputs_ok", True)}
    except Exception as exc:  # noqa: BLE001 - an unattended run must always report
        status["errors"].append(f"{type(exc).__name__}: {exc}")
        log.error("run failed: %s\n%s", exc, traceback.format_exc())
    finally:
        try:
            status["finished_at_utc"] = now_fn().isoformat()
            rep = data_dir / "reports"
            rep.mkdir(parents=True, exist_ok=True)
            (rep / "last_run.json").write_text(json.dumps(status, indent=1, default=str),
                                               encoding="utf-8")
        finally:
            lock.unlink(missing_ok=True)
    return status


def _log_fetch(comp, a, client, steps, log) -> None:
    steps["fetch"] = {"ok": a.ok, "requests": client.requests_sent, "fixtures": a.n_fixtures,
                      "errors": a.errors, "warnings": a.warnings}
    log.info("%s: fetched %d fixtures in %d requests; checks ok=%s", comp, a.n_fixtures,
             client.requests_sent, a.ok)
    for m in a.errors + a.warnings:
        log.warning("%s check: %s", comp, m)


def _log_collect(comp, summary, inputs, n_out, steps, log) -> None:
    summary["outcomes_appended"] = n_out
    summary["abstain_reasons"] = inputs.errors
    summary["inputs_ok"] = not inputs.errors  # False: the competition is blocked
    steps["collect"] = summary
    log.info("%s collect: %s", comp, json.dumps({k: v for k, v in summary.items()
                                                 if k != "abstain_reasons"}))
    for e in inputs.errors:
        log.warning("%s abstain reason: %s", comp, e)


def _fetch_failed(comp, exc, steps, status, log) -> None:
    msg = f"fetch failed: {exc}" if comp == "PL" else f"{comp} fetch failed: {exc}"
    status["errors"].append(msg)
    steps["fetch"] = {"ok": False, "error": str(exc)}
    log.error("%s (continuing with snapshots already held)", msg)


def _run_pl(data_dir, led, steps, status, fetch, now_fn, log) -> None:
    from notadegen.ingest import football_data_org as fdo
    from notadegen.prospective import build_inputs, collect, load_model_sets, record_outcomes
    from notadegen.snapshots import SnapshotStore
    from notadegen.store import DB_NAME, read_build

    db = data_dir / DB_NAME
    if not db.exists():
        raise RuntimeError(f"no database at {db}; run `notadegen ingest` once")
    tables, run = _with_db_retries(lambda: read_build(db), log)
    store = SnapshotStore(data_dir)
    if fetch:
        try:
            client = fdo.FootballDataOrgClient(fdo.load_api_key(), store)
            cur = fdo.fetch_current(client, {t["team_id"] for t in tables["team"]},
                                    competition="PL")
            _log_fetch("PL", cur.assessment, client, steps, log)
        except (fdo.CredentialsMissing, fdo.ApiError, fdo.SchemaError, OSError) as exc:
            _fetch_failed("PL", exc, steps, status, log)
    inputs = build_inputs(tables, run, store, now_fn())
    n_out = record_outcomes(led, inputs)
    _log_collect("PL", collect(led, inputs, load_model_sets()), inputs, n_out, steps, log)


def _run_cl(data_dir, led, steps, status, fetch, now_fn, log) -> None:
    from notadegen.cl import live
    from notadegen.ingest import football_data_org as fdo
    from notadegen.prospective import record_outcomes
    from notadegen.snapshots import SnapshotStore

    if not live.history_path(data_dir).exists():
        steps["skipped"] = "no Champions League history: run `notadegen cl-ingest` once"
        log.info("CL skipped: %s", steps["skipped"])
        return
    store = SnapshotStore(data_dir)
    if fetch:
        try:
            history, _ = live.load_history(data_dir, store)
            client = fdo.FootballDataOrgClient(fdo.load_api_key(), store)
            cur = live.fetch_cl_current(client, history)
            _log_fetch("CL", cur.assessment, client, steps, log)
        except (fdo.CredentialsMissing, fdo.ApiError, fdo.SchemaError, OSError) as exc:
            _fetch_failed("CL", exc, steps, status, log)
    inputs = live.build_cl_inputs(data_dir, store, now_fn())
    n_out = record_outcomes(led, inputs)
    _log_collect("CL", live.collect_cl(led, inputs), inputs, n_out, steps, log)
