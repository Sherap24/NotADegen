"""Experiment: does domestic-league strength (global club Elo) improve CL 90-minute forecasts?

See docs/research/cl_domestic_strength.md. Never touches the CL test split and never writes into
data/: the domestic frame and all outputs go to --work (default /tmp/cl_domestic).

    uv run python scripts/experiment_cl_domestic.py ingest --domestic-dir /tmp/domsrc/football.json
    uv run python scripts/experiment_cl_domestic.py dev          # grid on CL dev only
    uv run python scripts/experiment_cl_domestic.py validation   # dev-chosen config, once

``--domestic-dir`` is a clone of openfootball/football.json at the pinned commit; without it the
pinned files are downloaded from raw.githubusercontent.com.
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
import time
from pathlib import Path

import pandas as pd

from notadegen.cl.build import content_hash, load_frame
from notadegen.cl.evaluate import CL_SPLITS, cl_walk_forward, load_cl_config
from notadegen.cl.global_elo import DOMESTIC_PINNED_REF, ingest_domestic
from notadegen.evaluation.metrics import summarize
from notadegen.snapshots import SnapshotStore

ROOT = Path(__file__).resolve().parents[1]
HEADLINE = ["logloss_1x2", "brier_1x2", "rps_1x2", "logloss_total", "logloss_over_2_5",
            "logloss_btts", "logloss_exact_score"]
# Small dev grid, fixed before any run: K domestic vs CL, CL home advantage, season regression,
# league offsets (off, or K 5 / 10 with half the offset shrunk away each season).
GRID = {"k_dom": [10.0, 20.0], "k_cl": [20.0, 30.0, 40.0], "hfa_cl": [50.0, 70.0],
        "season_regression": [0.1, 0.25],
        "offsets": [None, (5.0, 0.5), (10.0, 0.5)]}
# Extension, added after the first grid's best sat on its edge (K 20/40, HFA 70, regression 0.1):
# one step further along each edge. Still development data only.
GRID_EXT = {"k_dom": [20.0, 30.0], "k_cl": [40.0, 50.0], "hfa_cl": [70.0, 90.0],
            "season_regression": [0.05, 0.1], "offsets": [None, (5.0, 0.5)]}
FIXED = {"hfa_dom": 60.0, "newcomer_offset": -50.0, "assoc_weight": 1.0, "entry_offset": -100.0,
         "goal_window_days": 2190, "goal_half_life_days": 1095.0, "safeguards": True}


def baselines() -> list[dict]:
    models = load_cl_config()["models"]
    poisson = next(m for m in models if m["model"] == "poisson")
    elo_cl = next(m for m in models if m["model"] == "elo_cl" and "label" not in m)
    naive = next(m for m in models if m["model"] == "naive")
    return [naive, poisson, elo_cl]


def grid_cfgs(path: Path, grids: tuple[dict, ...] = (GRID, GRID_EXT)) -> list[dict]:
    out, seen = [], set()
    for grid in grids:
        for c in _grid(path, grid):
            if c["label"] not in seen:
                seen.add(c["label"])
                out.append(c)
    return out


def _grid(path: Path, grid: dict) -> list[dict]:
    out = []
    keys = list(grid)
    for vals in itertools.product(*(grid[k] for k in keys)):
        g = dict(zip(keys, vals, strict=True))
        off = g.pop("offsets")
        label = "g_kd{k_dom:g}_kc{k_cl:g}_h{hfa_cl:g}_sr{season_regression:g}".format(**g)
        label += "_off" + ("none" if off is None else f"{off[0]:g}")
        out.append({"model": "elo_global", "label": label, **FIXED, **g,
                    "offset_k": None if off is None else off[0],
                    "offset_regression": 0.5 if off is None else off[1],
                    "domestic_path": str(path)})
    return out


def cl_frame(args) -> pd.DataFrame:
    return load_frame(Path(args.cl_csv))


def cmd_ingest(args) -> int:
    work = Path(args.work)
    store = SnapshotStore(work / "data")
    rep = ingest_domestic(store, work / "data",
                          local_dir=Path(args.domestic_dir) if args.domestic_dir else None,
                          cl_frame=cl_frame(args))
    rep["pinned_ref"] = DOMESTIC_PINNED_REF
    (work / "ingest_report.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    sev = pd.Series([i["severity"] for i in rep["issues"]]).value_counts().to_dict()
    print(json.dumps({k: rep[k] for k in ("n_matches", "n_played", "n_teams",
                                          "n_cl_clubs_matched", "source_urls")}, indent=1))
    print("issues by severity:", sev)
    for i in rep["issues"]:
        if i["severity"] != "warning":
            print(i["severity"].upper(), i["league"], i["season"], i["message"])
    return 1 if sev.get("error") else 0


def _row(summary: dict, name: str, ref: str | None) -> dict:
    m = summary["models"][name]
    row = {"model": name}
    for k in HEADLINE:
        row[k] = round(m[k]["mean"], 4)
    if ref and name != ref:
        pw = summary["models"][min(name, ref)]["pairwise_logloss_1x2"]
        d = pw.get(f"minus_{max(name, ref)}")
        if d:
            sign = 1 if name < ref else -1
            lo, hi = sorted((sign * d["ci95"][0], sign * d["ci95"][1]))
            row[f"d1x2_vs_{ref}"] = f"{sign * d['mean']:+.4f} [{lo:+.4f}, {hi:+.4f}]"
    return row


def _run(df, cfgs, split, n_boot):
    t = time.time()
    preds = cl_walk_forward(df, cfgs, CL_SPLITS[split])
    s = summarize(preds, n_boot=n_boot)
    print(f"  {split}: {len(cfgs)} models, {s['n_fixtures']} fixtures, {time.time() - t:.0f}s",
          file=sys.stderr)
    return preds, s


def cmd_dev(args) -> int:
    work = Path(args.work)
    df = cl_frame(args)
    path = work / "data" / "cl" / "domestic_matches.csv"
    cfgs = grid_cfgs(path)
    out = work / "dev_grid.csv"
    done = pd.read_csv(out) if out.exists() else pd.DataFrame(columns=["model"])
    todo = [c for c in cfgs if c["label"] not in set(done["model"])]
    rows = done.to_dict("records")
    for i in range(0, len(todo), args.batch):
        _, s = _run(df, todo[i:i + args.batch], "dev", 200)
        rows += [{"model": m, **{k: s["models"][m][k]["mean"] for k in HEADLINE}}
                 for m in s["models"]]
        grid = pd.DataFrame(rows).sort_values("logloss_1x2")
        grid.to_csv(out, index=False)  # resumable
    grid = pd.DataFrame(rows).sort_values("logloss_1x2")
    grid = grid[grid["model"].isin({c["label"] for c in cfgs})]
    print(grid.head(15).to_string(index=False))
    best = next(c for c in cfgs if c["label"] == grid.iloc[0]["model"])
    # Ablation: the best configuration of the other offset family.
    other = grid[grid["model"].str.endswith("_offnone") != best["label"].endswith("_offnone")]
    alt = next(c for c in cfgs if c["label"] == other.iloc[0]["model"])
    chosen = {"best": best, "ablation": alt, "n_configs": len(grid)}
    (work / "dev_choice.json").write_text(json.dumps(chosen, indent=1), encoding="utf-8")
    final = _final(chosen)
    _report(df, final, "dev", work, args.n_boot)
    return 0


def _final(chosen: dict) -> list[dict]:
    alt = chosen["ablation"]
    alt_label = "elo_global_off" if alt["offset_k"] is not None else "elo_global_nooff"
    return [*baselines(), {**chosen["best"], "label": "elo_global"}, {**alt, "label": alt_label}]


def _report(df, cfgs, split, work, n_boot):
    preds, s = _run(df, cfgs, split, n_boot)
    s["data_content_hash"] = content_hash(df)
    (work / f"{split}_summary.json").write_text(json.dumps(s, indent=1, default=str),
                                                encoding="utf-8")
    preds.to_csv(work / f"{split}_preds.csv", index=False)
    tab = pd.DataFrame([{**_row(s, m, "elo_cl"),
                         **{k: v for k, v in _row(s, m, "poisson").items()
                            if k.startswith("d1x2")}} for m in s["models"]])
    print(tab.to_string(index=False))
    cal = pd.DataFrame([{"model": m, **{f"{c}_{k}": s["models"][m]["calibration"][c][k]
                                        for c in ("p_home", "p_draw", "p_away", "p_over_2_5",
                                                  "p_btts") for k in ("slope", "ece")}}
                        for m in s["models"]]).round(3)
    print(cal.to_string(index=False))
    for ref in ("elo_cl", "poisson"):
        print(f"paired differences elo_global - {ref} (mean [95% CI], block bootstrap):")
        for k in HEADLINE:
            d = _paired(s, preds, "elo_global", ref, k, n_boot)
            print(f"  {k}: {d}")
    return s


def _paired(s, preds, a, b, metric, n_boot):
    from notadegen.evaluation.metrics import _blocks, bootstrap, per_match_losses
    ok = preds[~preds["abstained"]].sort_values(["model", "fixture_id"])
    la = per_match_losses(ok[ok["model"] == a].reset_index(drop=True))[metric].to_numpy()
    pb = ok[ok["model"] == b].reset_index(drop=True)
    lb = per_match_losses(pb)[metric].to_numpy()
    if len(la) != len(lb):
        raise ValueError("paired comparison needs identical fixture sets")
    d = la - lb
    lo, hi = bootstrap(d, _blocks(pb["kickoff_utc"]), n_boot=n_boot)
    return f"{d.mean():+.4f} [{lo:+.4f}, {hi:+.4f}]"


def cmd_validation(args) -> int:
    work = Path(args.work)
    if args.split == "test":
        sys.exit("this experiment never evaluates the test split")
    df = cl_frame(args)
    chosen = json.loads((work / "dev_choice.json").read_text(encoding="utf-8"))
    final = _final(chosen)
    _report(df, final, "validation", work, args.n_boot)
    return 0


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=["ingest", "dev", "validation"])
    p.add_argument("--work", default="/tmp/cl_domestic")
    p.add_argument("--cl-csv", default=str(ROOT / "data" / "cl" / "cl_matches.csv"))
    p.add_argument("--domestic-dir", default=None)
    p.add_argument("--n-boot", type=int, default=1000)
    p.add_argument("--batch", type=int, default=24)
    p.add_argument("--split", default="validation")
    args = p.parse_args()
    Path(args.work).mkdir(parents=True, exist_ok=True)
    return {"ingest": cmd_ingest, "dev": cmd_dev, "validation": cmd_validation}[args.stage](args)


if __name__ == "__main__":
    raise SystemExit(main())
