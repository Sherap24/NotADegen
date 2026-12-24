"""Research experiment: score-driven ratings and the three-model average, development split only.

Step 1 (fair test): for each season 2009/10-2022/23, choose the score-driven settings by maximum
likelihood on earlier seasons only, forecast the season walk-forward at T-24h, and compare with
frozen Dixon-Coles v1, Elo v1 and equal-weight averages.
Step 2 (final settings): choose the settings once on the whole development split
(2001/02-2022/23). These go into config/models_v4_average_candidate.json.

The test season and the 2026/27 hold-out are never read. Validation (2023/24-2024/25) is read only
by ``--check-validation``, which scores the frozen config and chooses nothing.

Usage: uv run python scripts/experiment_score_driven.py --data-dir data [--check-validation]
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from notadegen.availability import RETRO_V1
from notadegen.cli import load_tables
from notadegen.evaluation.metrics import _blocks, bootstrap, per_match_losses
from notadegen.evaluation.protocol import ROOT, SPLITS, load_config
from notadegen.evaluation.walkforward import walk_forward
from notadegen.matches import match_frame, played
from notadegen.models.base import match_dates
from notadegen.models.score_driven import ScoreDrivenConfig, ScoreDrivenModel

FIELDS = ("attack_step", "defence_step", "carryover", "home_start", "home_step")
# The likelihood is nearly flat in the home-advantage settings, so search from two starts.
STARTS = ((0.013, 0.013, 0.95, 0.4, 0.004), (0.013, 0.013, 0.93, 0.3, 0.0005))
SCORED = [s for s in SPLITS["dev"] if s >= "2009/10"]
CONFIG = ROOT / "config" / "models_v4_average_candidate.json"
P = ["p_home", "p_draw", "p_away"]


def choose_settings(df: pd.DataFrame, seasons: list[str]) -> dict:
    """Maximum likelihood on ``seasons``; earlier matches only warm the ratings up."""
    tr = played(df[df["season"] <= max(seasons)])
    tr = tr.iloc[np.argsort(match_dates(tr).to_numpy(), kind="stable")]
    use = tr["season"].isin(seasons).to_numpy()
    goals = tr[["fthg", "ftag"]].to_numpy(float)[use]
    unit = np.array([0.01, 0.01, 0.1, 0.1, 0.01])

    def nll(z):
        try:
            cfg = ScoreDrivenConfig(**dict(zip(FIELDS, (z * unit).tolist(), strict=True)))
            lam = ScoreDrivenModel(cfg).replay(tr)[use]
        except ValueError:
            return np.inf
        return float(np.sum(lam - goals * np.log(lam)))

    fits = [minimize(nll, np.array(start) / unit, method="Nelder-Mead",
                     options={"maxfev": 500, "xatol": 0.01, "fatol": 0.01}) for start in STARTS]
    res = min(fits, key=lambda f: f.fun)
    return dict(zip(FIELDS, (res.x * unit).tolist(), strict=True))


def forecast_season(job: tuple[pd.DataFrame, str]) -> tuple[dict, pd.DataFrame]:
    df, season = job
    settings = choose_settings(df, [s for s in SPLITS["dev"] if s < season])
    base = [c for c in load_config()["models"] if c["model"] in ("dixon_coles", "elo")]
    return settings, walk_forward(df, [*base, {"model": "score_driven", **settings}], [season])


def check_validation(df: pd.DataFrame) -> None:
    dc = next(c for c in load_config()["models"] if c["model"] == "dixon_coles")
    pred = walk_forward(df, [dc, *load_config(CONFIG)["models"]], SPLITS["validation"])
    if pred["abstained"].any():
        raise SystemExit("a model abstained; the comparison would not be paired")
    loss = {m: per_match_losses(g.sort_values("fixture_id").reset_index(drop=True))
            for m, g in pred.groupby("model")}
    blocks = _blocks(pred[pred["model"] == "average"].sort_values("fixture_id")["kickoff_utc"])
    print(f"validation, {len(blocks)} matches: average minus Dixon-Coles")
    for k in ("logloss_1x2", "rps_1x2", "logloss_total", "logloss_over_2_5", "logloss_btts",
              "logloss_exact_score"):
        a, b = loss["average"][k].to_numpy(), loss["dixon_coles"][k].to_numpy()
        lo, hi = bootstrap(a - b, blocks, n_boot=2000)
        print(f"  {k:20s} {a.mean():.4f} vs {b.mean():.4f}  "
              f"{(a - b).mean():+.4f} [{lo:+.4f}, {hi:+.4f}]")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--check-validation", action="store_true")
    args = ap.parse_args()
    df = match_frame(load_tables(argparse.Namespace(data_dir=str(Path(args.data_dir)))), RETRO_V1)
    if args.check_validation:
        return check_validation(df[df["season"] <= max(SPLITS["validation"])])
    df = df[df["season"] <= max(SPLITS["dev"])]
    with ProcessPoolExecutor() as pool:
        final = pool.submit(choose_settings, df, SPLITS["dev"])
        runs = list(pool.map(forecast_season, [(df, s) for s in SCORED]))
    print("settings chosen on earlier seasons only:")
    for season, (settings, _) in zip(SCORED, runs, strict=True):
        print(" ", season, {k: round(v, 4) for k, v in settings.items()})
    pred = pd.concat([p for _, p in runs], ignore_index=True)
    if pred["abstained"].any():
        raise SystemExit("a model abstained; the comparison would not be paired")
    meta = pred.drop_duplicates("fixture_id").set_index("fixture_id")
    probs = {m: g.set_index("fixture_id").loc[meta.index, P].to_numpy()
             for m, g in pred.groupby("model")}
    dc, elo, sd = probs["dixon_coles"], probs["elo"], probs["score_driven"]
    probs["average: dc + elo"] = (dc + elo) / 2
    probs["average: all three"] = (dc + elo + sd) / 3
    result = np.sign(meta["ftag"] - meta["fthg"]).to_numpy(int) + 1
    loss = {m: -np.log(p[np.arange(len(p)), result]) for m, p in probs.items()}
    blocks = _blocks(meta["kickoff_utc"])

    def diff(a: str, b: str) -> str:
        d = loss[a] - loss[b]
        lo, hi = bootstrap(d, blocks, n_boot=2000)
        return f"{d.mean():+.4f} [{lo:+.4f}, {hi:+.4f}]"

    print(f"\n1X2 log loss, {SCORED[0]}-{SCORED[-1]}, {len(meta)} matches")
    for m, x in loss.items():
        print(f"  {m:20s} {x.mean():.4f}  minus Dixon-Coles {diff(m, 'dixon_coles')}")
    print("  all three minus dc + elo", diff("average: all three", "average: dc + elo"))
    by_season = pd.Series(loss["average: all three"] - loss["dixon_coles"],
                          index=meta["season"]).groupby(level=0).mean()
    print(f"  all three beats Dixon-Coles in {(by_season < 0).sum()} of {len(by_season)} seasons")
    print("\nfinal settings, whole development split:")
    print({k: round(v, 4) for k, v in final.result().items()})


if __name__ == "__main__":
    main()
