"""Evaluation protocol: fixed splits, dev-only tuning, frozen configs and a guarded test set.

* Burn-in 2000/01 (history only), development 2001/02-2022/23 (tuning happens here and only
  here), validation 2023/24-2024/25 (checked once tuning is done), test 2025/26 (untouched until
  the configuration is frozen), and 2026/27-to-date as a supplementary hold-out.
* ``config/models.json`` holds the frozen configuration; its hash is recorded with every test
  run in ``config/test_runs.jsonl``. If a test run exists for an earlier hash, the test set is no
  longer untouched and reports say so.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

SPLITS = {
    "dev": [f"{y}/{str(y + 1)[2:]}" for y in range(2001, 2023)],
    "validation": ["2023/24", "2024/25"],
    "test": ["2025/26"],
    "holdout_2026": ["2026/27"],
}

ROOT = Path(__file__).resolve().parents[3]
CONFIG_PATH = ROOT / "config" / "models.json"
TEST_LOG = ROOT / "config" / "test_runs.jsonl"

GRIDS: dict[str, list[dict]] = {
    "naive": [{"model": "naive", "window_days": d} for d in (365, 3 * 365)],
    "poisson": [{"model": "poisson", "half_life_days": h, "ridge": r}
                for h in (180, 365, 730) for r in (1.0, 4.0)],
    "dixon_coles": [{"model": "dixon_coles", "half_life_days": h, "ridge": r}
                    for h in (180, 365, 730) for r in (1.0, 4.0)],
    "elo": [{"model": "elo", "k": k, "hfa": h} for k in (15.0, 20.0, 30.0) for h in (50.0, 80.0)],
}


FINGERPRINT_FILES = ("availability.py", "matches.py", "models/__init__.py", "models/base.py",
                     "models/goals.py", "models/elo.py", "models/naive.py", "models/totals.py",
                     "models/draws.py", "models/score_driven.py", "models/average.py",
                     "evaluation/walkforward.py")


def code_fingerprint() -> str:
    """Hash of the source files that determine forecasts (not metrics or reporting)."""
    pkg = Path(__file__).resolve().parents[1]
    h = hashlib.sha256()
    for rel in FINGERPRINT_FILES:
        h.update(rel.encode())
        h.update((pkg / rel).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:16]


def config_hash(models: list[dict]) -> str:
    return hashlib.sha256(json.dumps(models, sort_keys=True).encode()).hexdigest()[:16]


def load_config(path: Path = CONFIG_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def freeze(models: list[dict], note: str, path: Path = CONFIG_PATH) -> dict:
    doc = {"frozen_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
           "config_hash": config_hash(models), "selection": note, "models": models}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return doc


def test_runs(path: Path = TEST_LOG) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def test_status(current_hash: str, path: Path = TEST_LOG) -> str:
    runs = test_runs(path)
    if not runs:
        return "untouched"
    if any(r["config_hash"] != current_hash for r in runs):
        others = sorted({r["config_hash"] for r in runs} - {current_hash})
        return ("NOT untouched: the test set was also evaluated under another configuration "
                f"({', '.join(others)})")
    return f"evaluated {len(runs)} time(s) with this frozen configuration only"


def guard_test(cfg: dict) -> None:
    if cfg.get("config_hash") != config_hash(cfg["models"]):
        raise RuntimeError("config/models.json was edited after freezing; re-freeze first")


def log_test_run(cfg: dict, summary_hash: str, path: Path = TEST_LOG, *,
                 data_content_hash: str | None = None, policy: str | None = None) -> None:
    """Append one test-split evaluation. Entries before 2026-12-09T19:40Z lack the code
    fingerprint, data hash and policy fields (added after the independent review)."""
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"run_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
                             "config_hash": cfg["config_hash"],
                             "code_fingerprint": code_fingerprint(),
                             "data_content_hash": data_content_hash, "policy": policy,
                             "summary_hash": summary_hash}) + "\n")
