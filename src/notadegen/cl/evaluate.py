"""Champions League walk-forward evaluation, splits and test guard.

Splits (by season, chosen before any CL model was fitted):

* burn-in 2011/12-2012/13: training history only;
* development 2013/14-2021/22: all tuning happens here;
* validation 2022/23-2023/24: checked once the dev choice is made;
* test 2024/25-2025/26: the new 36-club league-phase format, evaluated once for the frozen
  ``config/models_cl_v1.json``; each run is logged to ``config/test_runs_cl.jsonl``.

Targets are 90-minute scores of non-neutral matches; neutral-venue matches (finals, the 2019/20
Lisbon rounds) stay in the training data. Forecasts are made at T-24h under RETRO_V1 with the
same leakage assertions as the league backtest (``anchor_batches``).
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

from notadegen.availability import RETRO_V1
from notadegen.cl.global_elo import DomesticDataMissing
from notadegen.cl.models import build_cl_model
from notadegen.evaluation.protocol import config_hash
from notadegen.evaluation.walkforward import anchor_batches, prediction_rows

ROOT = Path(__file__).resolve().parents[3]
CL_CONFIG_PATH = ROOT / "config" / "models_cl_v1.json"
CL_TEST_LOG = ROOT / "config" / "test_runs_cl.jsonl"
CL_SPLITS = {
    "dev": [f"{y}/{str(y + 1)[2:]}" for y in range(2013, 2022)],
    "validation": ["2022/23", "2023/24"],
    "test": ["2024/25", "2025/26"],
}
CL_FINGERPRINT_FILES = ("cl/parse.py", "cl/build.py", "cl/models.py", "cl/global_elo.py",
                        "cl/evaluate.py", "cl/live.py", "cl/ties.py", "prospective.py",
                        "models/elo.py", "models/goals.py", "models/naive.py", "models/base.py",
                        "evaluation/walkforward.py", "availability.py")


def cl_code_fingerprint() -> str:
    pkg = Path(__file__).resolve().parents[1]
    h = hashlib.sha256()
    for rel in CL_FINGERPRINT_FILES:
        h.update(rel.encode())
        h.update((pkg / rel).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:16]


def cl_walk_forward(df: pd.DataFrame, model_cfgs: list[dict], seasons: list[str], *,
                    horizon: timedelta = timedelta(hours=24)) -> pd.DataFrame:
    out, targets = [], None
    for anchor, tgt, train, all_targets in anchor_batches(df, seasons, horizon=horizon,
                                                          policy=RETRO_V1):
        targets = all_targets
        for cfg in model_cfgs:
            name = cfg.get("label", cfg["model"])
            try:
                model = build_cl_model(cfg).fit(train, anchor)
                blind = tgt.drop(columns=["fthg", "ftag", "status", "result_available_utc",
                                          "decided_by", "aet_h", "aet_a", "pen_h", "pen_a",
                                          "ht_h", "ht_a"])
                rows = prediction_rows(name, tgt, model.predict_matrix(blind))
                rows["abstained"], rows["abstain_reason"] = False, None
            except DomesticDataMissing:
                raise  # a missing input file is a setup error, not a model abstention
            except (ValueError, FloatingPointError) as exc:
                rows = pd.DataFrame({"model": name, "fixture_id": tgt["fixture_id"].to_numpy(),
                                     "abstained": True, "abstain_reason": str(exc)})
            rows["n_train"] = len(train)
            out.append(rows)
    if targets is None:
        raise ValueError(f"no played CL matches in {seasons}")
    preds = pd.concat(out, ignore_index=True)
    meta = targets[["fixture_id", "season", "kickoff_utc", "forecast_time_utc", "anchor_utc",
                    "home", "away", "home_team_id", "away_team_id", "fthg", "ftag", "stage",
                    "neutral"]]
    preds = preds.merge(meta, on="fixture_id", how="left")
    return preds[~preds["neutral"].astype(bool)].reset_index(drop=True)


def load_cl_config(path: Path = CL_CONFIG_PATH) -> dict:
    cfg = json.loads(path.read_text(encoding="utf-8"))
    if cfg.get("config_hash") != config_hash(cfg["models"]):
        raise RuntimeError(f"{path.name} was edited after freezing; re-freeze first")
    return cfg


def cl_test_runs(path: Path = CL_TEST_LOG) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def cl_test_status(current_hash: str, path: Path = CL_TEST_LOG) -> str:
    runs = cl_test_runs(path)
    if not runs:
        return "untouched"
    others = sorted({r["config_hash"] for r in runs} - {current_hash})
    if others:
        return f"NOT untouched: also evaluated under {', '.join(others)}"
    return f"evaluated {len(runs)} time(s) with this frozen configuration only"


def log_cl_test_run(cfg: dict, summary_hash: str, data_hash: str,
                    path: Path = CL_TEST_LOG, *, domestic_sha256: str | None = None) -> None:
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"run_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
                             "config_hash": cfg["config_hash"],
                             "code_fingerprint": cl_code_fingerprint(),
                             "data_content_hash": data_hash, "policy": RETRO_V1.name,
                             "summary_hash": summary_hash,
                             "domestic_sha256": domestic_sha256}) + "\n")
