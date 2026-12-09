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
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from notadegen.timeutil import require_utc

GENESIS = "0" * 64
LEDGER_SCHEMA = "ledger_v1"
# Documented pre-match horizons. A collection run assigns a fixture to the bucket whose window
# contains its lead time: T-72h for leads in (24h, 72h], T-24h for (3h, 24h], T-3h for (0, 3h].
HORIZONS: tuple[tuple[str, float], ...] = (("T-72h", 72.0), ("T-24h", 24.0), ("T-3h", 3.0))
MATRIX_GOALS = 10  # score matrix stored for 0..10 goals each side (rest folded into the edges)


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

    def __post_init__(self):
        self.path = Path(self.path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    # -- reading -----------------------------------------------------------------------------
    def records(self) -> list[dict]:
        if not self.path.exists():
            return []
        lines = self.path.read_text(encoding="utf-8").splitlines()
        return [json.loads(x) for x in lines if x.strip()]

    def verify(self) -> tuple[bool, str, str]:
        """(ok, message, head hash)."""
        prev = GENESIS
        for i, r in enumerate(self.records()):
            body = {k: v for k, v in r.items() if k != "record_hash"}
            if r.get("seq") != i or r.get("prev_hash") != prev:
                return False, f"chain broken at line {i + 1} (sequence or previous hash)", prev
            if _hash(prev, body) != r.get("record_hash"):
                return False, f"record at line {i + 1} was modified", prev
            prev = r["record_hash"]
        return True, "ok", prev

    # -- writing -----------------------------------------------------------------------------
    def _append(self, body: dict) -> dict:
        ok, msg, head = self.verify()
        if not ok:
            raise LedgerError(f"ledger failed verification, refusing to append: {msg}")
        n = len(self.records())
        body = {**body, "schema": LEDGER_SCHEMA, "seq": n, "prev_hash": head}
        rec = {**body, "record_hash": _hash(head, body)}
        line = _canonical(rec)
        with self.path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(line + "\n")
        return json.loads(line)

    def existing_keys(self) -> set[tuple]:
        return {(r["fixture_id"], r["model"], r["model_version"], r["horizon"])
                for r in self.records() if r["kind"] == "forecast"}

    def add_forecast(self, rec: dict) -> dict:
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
        if rec.get("is_synthetic"):
            raise LedgerError("synthetic inputs cannot enter the prospective ledger")
        for s in rec["data"].get("snapshots", []):
            if require_utc(datetime.fromisoformat(s["observed_at_utc"])) >= ft:
                raise LedgerError("an input snapshot was observed at or after the forecast time")
        key = (rec["fixture_id"], rec["model"], rec["model_version"], rec["horizon"])
        if key in self.existing_keys():
            raise LedgerError(f"already recorded: {key}")
        if not rec["abstained"] and "markets" not in rec:
            raise LedgerError("a non-abstained forecast needs its distribution")
        return self._append({"kind": "forecast", **rec})

    def add_outcome(self, *, fixture_id: str, fthg: int, ftag: int, status: str,
                    observed_at_utc: datetime, snapshot_id: str | None, source: str,
                    kickoff_utc: datetime) -> dict | None:
        """Append a final result. Skips an identical latest outcome (idempotent)."""
        obs = require_utc(observed_at_utc)
        if not obs > require_utc(kickoff_utc):
            raise LedgerError("an outcome must be observed after kickoff")
        latest = self.outcomes().get(fixture_id)
        if latest and (latest["fthg"], latest["ftag"], latest["status"]) == (fthg, ftag, status):
            return None
        return self._append({"kind": "outcome", "fixture_id": fixture_id, "fthg": int(fthg),
                             "ftag": int(ftag), "status": status, "observed_at_utc": obs,
                             "snapshot_id": snapshot_id, "source": source,
                             "correction": latest is not None})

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
                df[c] = pd.to_datetime(df[c], utc=True)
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
        f = f[~f["abstained"].astype(bool)].copy()
        oc = self.outcomes()
        f["fthg"] = f["fixture_id"].map(lambda x: oc.get(x, {}).get("fthg"))
        f["ftag"] = f["fixture_id"].map(lambda x: oc.get(x, {}).get("ftag"))
        f = f[f["fthg"].notna()].copy()
        if f.empty:
            return f
        recs = {(r["fixture_id"], r["model"], r["model_version"], r["horizon"]): r
                for r in self.records() if r["kind"] == "forecast"}
        exact = []
        for row in f.itertuples():
            m = recs[(row.fixture_id, row.model, row.model_version, row.horizon)]["score_matrix"]
            g = len(m) - 1
            exact.append(m[min(int(row.fthg), g)][min(int(row.ftag), g)])
        f["p_score_actual"] = exact
        f["fthg"], f["ftag"] = f["fthg"].astype(int), f["ftag"].astype(int)
        return f
