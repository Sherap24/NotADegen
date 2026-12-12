"""Append-only prospective forecast ledger.

One JSON object per line in ``<data>/ledger/forecasts.jsonl``. Two record kinds:

``forecast``  a frozen pre-kickoff forecast: fixture identity, forecast time, horizon, the exact
              data snapshots used, model name/version/config hash/code fingerprint, the full
              market distribution and score matrix, data-availability warnings, or an explicit
              abstention with its reasons.
``outcome``   an observed final result, appended after the match with the snapshot it came from.
              A later correction is a new outcome record; the latest one is used for scoring.

Integrity: every record carries ``seq``, ``prev_hash`` and ``record_hash`` (sha256 over the
canonical JSON of the record and the previous hash). Editing, deleting or reordering any earlier
line breaks the chain, and ``verify`` / every ``append`` detects it. The ledger is never opened in
a mode other than append, forecasts are only accepted strictly before kickoff, and a second
forecast for the same (fixture, model, version, horizon) is refused.

Paper-only: the ledger stores probability forecasts for research evaluation. It holds no stakes,
prices, orders or recommendations.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from notadegen.timeutil import require_utc, utc_now

GENESIS = "0" * 64
LEDGER_SCHEMA = "ledger_v1"
# Documented pre-match horizons. A collection run assigns a fixture to the bucket whose window
# contains its lead time: T-72h for leads in (24h, 72h], T-24h for (3h, 24h], T-3h for (0, 3h].
HORIZONS: tuple[tuple[str, float], ...] = (("T-72h", 72.0), ("T-24h", 24.0), ("T-3h", 3.0))
MATRIX_GOALS = 10  # score matrix stored for 0..10 goals each side (rest folded into the edges)
# A forecast's claimed time must match the real wall-clock time at which it is written.
MAX_CLOCK_SKEW = timedelta(minutes=10)
RESERVED = {"kind", "schema", "seq", "prev_hash", "record_hash", "recorded_at_utc"}


def reason_code(reason: str) -> str:
    """Abstention reason with numbers removed, so "snapshot is 25.3 h old" and "... 26.1 h old"
    are the same reason and an hourly run during an outage does not re-record it."""
    import re
    return re.sub(r"\d+(?:\.\d+)?", "#", reason)


class LedgerError(RuntimeError):
    pass


def horizon_for(lead: timedelta) -> str | None:
    hours = lead.total_seconds() / 3600
    if hours <= 0:
        return None
    label = None
    for name, h in HORIZONS:
        if hours <= h:
            label = name
    return label


def _canonical(obj: dict) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=_default,
                      allow_nan=False)


def _default(o):
    if isinstance(o, datetime | pd.Timestamp):
        return require_utc(o.to_pydatetime() if isinstance(o, pd.Timestamp) else o).isoformat()
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.bool_):
        return bool(o)
    raise TypeError(f"not JSON serialisable: {type(o)}")


def _hash(prev: str, body: dict) -> str:
    return hashlib.sha256((prev + _canonical(body)).encode()).hexdigest()


def fold_matrix(m: np.ndarray, g: int = MATRIX_GOALS) -> list[list[float]]:
    """Score matrix 0..g each side, with all mass above g folded into the last row/column."""
    out = m[: g + 1, : g + 1].copy()
    out[g, :] += m[g + 1:, : g + 1].sum(axis=0)
    out[:, g] += m[: g + 1, g + 1:].sum(axis=1)
    out[g, g] += m[g + 1:, g + 1:].sum()
    return np.round(out, 12).tolist()


@dataclass
class Ledger:
    path: Path
    clock: Callable[[], datetime] = field(default=utc_now)  # injectable for tests only
    lock_timeout: float = 60.0
    # In-process cache of the parsed, verified file keyed by (size, mtime_ns): any change to the
    # file by anyone forces a full re-read and re-verification.
    _cache: tuple | None = field(default=None, init=False, repr=False, compare=False)
    _backup_cache: dict[Path, tuple] = field(default_factory=dict, init=False, repr=False,
                                             compare=False)

    def __post_init__(self):
        self.path = Path(self.path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def lock_path(self) -> Path:
        return self.path.with_suffix(self.path.suffix + ".lock")

    @contextmanager
    def _locked(self):
        """Exclusive lock file around verify + append, so overlapping collection runs (for
        example a scheduled task and a manual run) cannot interleave records."""
        deadline = time.monotonic() + self.lock_timeout
        while True:
            try:
                fd = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                break
            except FileExistsError:
                if time.monotonic() > deadline:
                    raise LedgerError(
                        f"ledger is locked by another run ({self.lock_path}); if no run is "
                        "active, delete that file") from None
                time.sleep(0.2)
        try:
            os.write(fd, str(os.getpid()).encode())
            yield
        finally:
            os.close(fd)
            self.lock_path.unlink(missing_ok=True)

    # -- reading -----------------------------------------------------------------------------
    def _stat(self) -> tuple | None:
        try:
            st = self.path.stat()
        except FileNotFoundError:
            return None
        return (st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino)

    def records(self) -> list[dict]:
        stat = self._stat()
        if stat is None:
            return []
        if self._cache is not None and self._cache[0] == stat:
            return list(self._cache[1])
        out = []
        try:
            data = self.path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise LedgerError("ledger is not valid UTF-8 (torn write?)") from exc
        if data and not data.endswith("\n"):
            raise LedgerError("last line has no newline (torn write or not valid JSON)")
        for i, line in enumerate(data.splitlines()):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
                if not isinstance(record, dict):
                    raise LedgerError(f"line {i + 1} is not a JSON object")
                out.append(record)
            except json.JSONDecodeError as exc:
                raise LedgerError(f"line {i + 1} is not valid JSON (torn write?)") from exc
        self._cache = (stat, out, None)
        return list(out)

    def verify(self) -> tuple[bool, str, str]:
        """(ok, message, head hash). Detects edits, deletions, reordering and torn lines; a
        truncated tail or a full rewrite is only detectable against a head hash recorded
        elsewhere (see ``anchor``)."""
        prev = GENESIS
        stat = self._stat()
        if stat is not None and self._cache is not None and self._cache[0] == stat \
                and self._cache[2] is not None:
            return True, "ok", self._cache[2]
        try:
            recs = self.records()
        except LedgerError as exc:
            return False, str(exc), prev
        for i, r in enumerate(recs):
            body = {k: v for k, v in r.items() if k != "record_hash"}
            if r.get("seq") != i or r.get("prev_hash") != prev:
                return False, f"chain broken at line {i + 1} (sequence or previous hash)", prev
            try:
                expected = _hash(prev, body)
            except ValueError:
                return False, f"record at line {i + 1} is not canonical JSON", prev
            if expected != r.get("record_hash"):
                return False, f"record at line {i + 1} was modified", prev
            prev = r["record_hash"]
        if stat is not None and self._cache is not None and self._cache[0] == stat:
            self._cache = (stat, self._cache[1], prev)  # verified: remember the head
        return True, "ok", prev

    def _backup_dirs(self) -> list[Path]:
        # The CLI and scheduler share this layout. Standalone ledgers have no implicit backups.
        if self.path.name != "forecasts.jsonl" or self.path.parent.name != "ledger":
            return []
        extra = os.environ.get("NOTADEGEN_BACKUP_DIR")
        return [self.path.parent.parent / "backups"] + ([Path(extra)] if extra else [])

    def _check_backup_continuity(self, directories: list[Path]) -> set[Path]:
        """Under the append lock, require every verified backup to be a ledger prefix."""
        records = self.records()
        present = self.path.exists()
        invalid = set()
        verified = set()
        observed = {}
        for directory in directories:
            try:
                candidates = [p for p in directory.iterdir() if p.match("forecasts-*.jsonl")]
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError as exc:
                raise LedgerError(f"cannot inspect backup directory {directory}: {exc}") from exc
            for path in candidates:
                try:
                    candidate = Ledger(path)
                    stat = candidate._stat()
                    if stat is None:
                        continue
                    cached = self._backup_cache.get(path)
                    if cached is not None and cached[0] == stat:
                        _, ok, count, head = cached
                    else:
                        ok, _, head = candidate.verify()
                        count = len(candidate.records()) if ok else None
                        if candidate._stat() != stat:
                            raise LedgerError(f"backup changed during verification: {path}")
                    observed[path] = (stat, ok, count, head)
                except OSError as exc:
                    raise LedgerError(f"cannot inspect backup {path}: {exc}") from exc
                if not ok:
                    invalid.add(path)
                    continue
                verified.add(path)
                if (not present or count > len(records)
                        or (count and records[count - 1]["record_hash"] != head)):
                    raise LedgerError(f"ledger is missing or is not an extension of backup {path}")
        self._backup_cache = observed
        if invalid and not verified:
            raise LedgerError("backup files exist but none passed ledger verification")
        return invalid

    def _verify_for_write(self, directories: list[Path]) -> tuple[str, set[Path]]:
        ok, msg, head = self.verify()
        if not ok:
            raise LedgerError(f"ledger failed verification, refusing to write: {msg}")
        return head, self._check_backup_continuity(directories)

    # -- writing -----------------------------------------------------------------------------
    def _append(self, kind: str, body: dict,
                prepare: Callable[[dict], dict | None] | None = None,
                check_clock: Callable[[datetime], None] | None = None) -> dict | None:
        bad = RESERVED & set(body)
        if bad:
            raise LedgerError(f"reserved fields in record: {sorted(bad)}")
        with self._locked():
            head, _ = self._verify_for_write(self._backup_dirs())
            if prepare is not None:
                body = prepare(body)
                if body is None:
                    return None
            n = len(self.records())
            prior = self._stat()
            recorded = require_utc(self.clock())
            if check_clock is not None:
                check_clock(recorded)
            full = {**body, "kind": kind, "schema": LEDGER_SCHEMA, "seq": n, "prev_hash": head,
                    "recorded_at_utc": recorded}
            rec = {**full, "record_hash": _hash(head, full)}
            line = (_canonical(rec) + "\n").encode("utf-8")
            flags = os.O_WRONLY | os.O_APPEND | getattr(os, "O_BINARY", 0)
            if prior is None:
                flags |= os.O_CREAT | os.O_EXCL
            fd = os.open(self.path, flags)
            rejected = False
            try:
                if check_clock is not None:
                    try:
                        check_clock(require_utc(self.clock()))
                    except (LedgerError, ValueError):
                        rejected = True
                        raise
                if os.write(fd, line) != len(line):
                    raise LedgerError("short ledger write; verify the ledger before recovery")
                os.fsync(fd)
            finally:
                os.close(fd)
                if rejected and prior is None:
                    self.path.unlink()
            written = json.loads(line)
            stat = self._stat()
            if self._cache is not None and prior is not None and self._cache[0] == prior \
                    and stat is not None and stat[0] == prior[0] + len(line) \
                    and stat[3] == prior[3]:
                # only our line was added: extend the verified cache instead of re-reading
                self._cache = (stat, self._cache[1] + [written], rec["record_hash"])
            else:
                self._cache = None
        return written

    def anchor(self) -> dict:
        """Head hash and record count to note outside the ledger (e.g. in the handoff)."""
        ok, msg, head = self.verify()
        return {"ok": ok, "message": msg, "records": len(self.records()) if ok else None,
                "head_hash": head, "at_utc": utc_now().isoformat()}

    def existing_keys(self) -> set[tuple]:
        """Keys with a real (non-abstained) forecast. The key includes the kickoff time, so a
        rescheduled fixture can be forecast again for its new date. An abstention does not
        block a later forecast in the same horizon (the abstention stays on record)."""
        return {(r["fixture_id"], r["model"], r["model_version"], r["horizon"],
                 r["kickoff_utc"])
                for r in self.records() if r["kind"] == "forecast" and not r["abstained"]}

    def _abstention_keys(self) -> set[tuple]:
        return {(r["fixture_id"], r["model"], r["model_version"], r["horizon"],
                 r["kickoff_utc"], tuple(reason_code(x) for x in r.get("abstain_reasons") or ()))
                for r in self.records() if r["kind"] == "forecast" and r["abstained"]}

    def add_forecast(self, rec: dict) -> dict | None:
        need = ("fixture_id", "kickoff_utc", "forecast_time_utc", "horizon", "model",
                "model_version", "config_hash", "code_fingerprint", "data", "warnings",
                "abstained")
        missing = [k for k in need if k not in rec]
        if missing:
            raise LedgerError(f"forecast record missing {missing}")
        ft = require_utc(pd.Timestamp(rec["forecast_time_utc"]).to_pydatetime())
        ko = require_utc(pd.Timestamp(rec["kickoff_utc"]).to_pydatetime())
        if not ft < ko:
            raise LedgerError("a forecast must be made strictly before kickoff")

        def check_clock(now):
            if not now < ko:
                raise LedgerError("the ledger clock is at or after kickoff")
            if abs(now - ft) > MAX_CLOCK_SKEW:
                raise LedgerError(f"forecast time {ft.isoformat()} differs from the real time "
                                  f"{now.isoformat()} by more than {MAX_CLOCK_SKEW}: back-dated "
                                  "or future-dated forecasts are not prospective")

        check_clock(require_utc(self.clock()))
        if rec.get("is_synthetic"):
            raise LedgerError("synthetic inputs cannot enter the prospective ledger")
        for s in rec["data"].get("snapshots", []):
            if require_utc(datetime.fromisoformat(s["observed_at_utc"])) >= ft:
                raise LedgerError("an input snapshot was observed at or after the forecast time")
        if not rec["abstained"] and "markets" not in rec:
            raise LedgerError("a non-abstained forecast needs its distribution")
        rec = {**rec, "kickoff_utc": ko.isoformat()}
        key = (rec["fixture_id"], rec["model"], rec["model_version"], rec["horizon"],
               rec["kickoff_utc"])

        def prepare(body):
            if body["abstained"]:
                reasons = tuple(reason_code(x) for x in body.get("abstain_reasons") or ())
                if (*key, reasons) in self._abstention_keys():
                    return None
            if key in self.existing_keys():
                raise LedgerError(f"already recorded: {key}")
            return body

        return self._append("forecast", rec, prepare, check_clock)

    def add_outcome(self, *, fixture_id: str, fthg: int, ftag: int, status: str,
                    observed_at_utc: datetime, snapshot_id: str | None, source: str,
                    kickoff_utc: datetime) -> dict | None:
        """Append a final result, skipping stale observations and identical outcomes."""
        obs = require_utc(observed_at_utc)
        kickoff = require_utc(kickoff_utc)
        if not obs > kickoff:
            raise LedgerError("an outcome must be observed after kickoff")
        if obs > require_utc(self.clock()) + MAX_CLOCK_SKEW:
            raise LedgerError("an outcome cannot be observed in the future")
        def prepare(body):
            latest = self.outcomes().get(fixture_id)
            if latest:
                if obs < pd.Timestamp(latest.get("observed_at_utc")):
                    return None
                if (latest["fthg"], latest["ftag"], latest["status"],
                        pd.Timestamp(latest.get("kickoff_utc"))) == (fthg, ftag, status, kickoff):
                    return None
            return {**body, "correction": latest is not None}

        return self._append("outcome", {
            "fixture_id": fixture_id, "fthg": int(fthg), "ftag": int(ftag), "status": status,
            "observed_at_utc": obs, "snapshot_id": snapshot_id, "source": source,
            "kickoff_utc": kickoff}, prepare)

    # -- views -------------------------------------------------------------------------------
    def forecasts(self) -> pd.DataFrame:
        rows = [r for r in self.records() if r["kind"] == "forecast"]
        if not rows:
            return pd.DataFrame()
        flat = []
        for r in rows:
            d = {k: v for k, v in r.items() if k not in ("markets", "score_matrix", "data")}
            d.update(r.get("markets") or {})
            d["snapshot_ids"] = ",".join(s["snapshot_id"][:12] for s in r["data"]["snapshots"])
            d["n_warnings"] = len(r["warnings"])
            flat.append(d)
        df = pd.DataFrame(flat)
        for c in ("kickoff_utc", "forecast_time_utc", "recorded_at_utc"):
            if c in df:
                df[c] = pd.to_datetime(df[c], utc=True, format="ISO8601")
        return df

    def outcomes(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for r in self.records():
            if r["kind"] == "outcome":
                out[r["fixture_id"]] = r
        return out

    def scored(self) -> pd.DataFrame:
        """Non-abstained forecasts joined with their latest outcome (resolved fixtures only)."""
        f = self.forecasts()
        if f.empty:
            return f
        recorded = f.get("recorded_at_utc")
        if recorded is None:
            return f.iloc[:0]
        on_time = (recorded < f["kickoff_utc"]) & (f["forecast_time_utc"] < f["kickoff_utc"])
        f = f[~f["abstained"].astype(bool) & on_time].copy()
        oc = self.outcomes()
        f["fthg"] = f["fixture_id"].map(lambda x: oc.get(x, {}).get("fthg"))
        f["ftag"] = f["fixture_id"].map(lambda x: oc.get(x, {}).get("ftag"))
        played_ko = f["fixture_id"].map(lambda x: oc.get(x, {}).get("kickoff_utc"))
        # A forecast made for a kickoff that was later moved is void, not scored.
        same = pd.to_datetime(played_ko, utc=True, format="ISO8601") == f["kickoff_utc"]
        f = f[f["fthg"].notna() & same].copy()
        if f.empty:
            return f
        recs = {r["seq"]: r for r in self.records() if r["kind"] == "forecast"}
        exact = []
        for row in f.itertuples():
            m = recs[row.seq]["score_matrix"]
            g = len(m) - 1
            exact.append(m[min(int(row.fthg), g)][min(int(row.ftag), g)])
        f["p_score_actual"] = exact
        f["fthg"], f["ftag"] = f["fthg"].astype(int), f["ftag"].astype(int)
        return f
