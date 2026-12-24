"""Score the season simulator on past Premier League seasons (docs/season_simulator.md).

Rules fixed before the first run:

* Four checkpoints a season: before the first match, and when 25%, 50% and 75% of matches have
  been played. Only results and points deductions known at the checkpoint are used.
* ``strength_sd`` is chosen on 2005/06 to 2022/23 by the lowest mean ranked probability score of
  the final position. 2023/24 and 2024/25 are then scored once with that value.
* The comparison is the same simulator with the league-average model: it knows the table and the
  fixtures left, and nothing about how good the clubs are.
* 2025/26, the frozen test season, is not used.

Usage: ``uv run notadegen ingest`` once, then ``uv run python scripts/backtest_season.py``.
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from notadegen.availability import RETRO_V1
from notadegen.evaluation.metrics import calibration
from notadegen.evaluation.protocol import load_config
from notadegen.matches import available_before, match_frame, played
from notadegen.models import build_model
from notadegen.models.base import match_dates
from notadegen.season import BOTTOM, STRENGTH_SD, TOP, league_table, rank, simulate
from notadegen.store import DB_NAME, read_build

DEV = [f"{y}/{str(y + 1)[2:]}" for y in range(2005, 2023)]
VALIDATION = ["2023/24", "2024/25"]
CHECKPOINTS = (0.0, 0.25, 0.5, 0.75)
GRID = (0.0, 0.05, 0.1, 0.15, 0.2, 0.25)
EVENTS = ("champion", "top_four", "relegated")
# (season, club, date announced, change in points). A change counts from the following day.
# Portsmouth: https://www.aljazeera.com/sports/2010/3/17/points-deduction-dooms-portsmouth
# Everton: https://www.skysports.com/football/news/11095/13075486/ (17 Nov 2023, 26 Feb 2024)
#          https://www.cnbc.com/2024/04/08/everton-loses-points-for-second-breach-of-financial-rules-league-says.html
# Forest: https://global.espn.com/football/story/_/id/39758929/
DEDUCTIONS = [("2009/10", "Portsmouth", "2010-03-17", -9),
              ("2023/24", "Everton", "2023-11-17", -10),
              ("2023/24", "Everton", "2024-02-26", 4),
              ("2023/24", "Nottingham Forest", "2024-03-18", -4),
              ("2023/24", "Everton", "2024-04-08", -2)]


def deductions(season_rows: pd.DataFrame, season: str, at: pd.Timestamp | None) -> dict[str, int]:
    ids = dict(zip(season_rows["home"], season_rows["home_team_id"], strict=True))
    out: dict[str, int] = {}
    for s, club, day, change in DEDUCTIONS:
        if s == season and (at is None or pd.Timestamp(day, tz="UTC") + pd.Timedelta(days=1) <= at):
            out[ids[club]] = out.get(ids[club], 0) + change
    return out


def checkpoint_times(rows: pd.DataFrame) -> list[pd.Timestamp]:
    first = match_dates(rows).min().floor("D")
    known = rows["result_available_utc"].sort_values().reset_index(drop=True)
    return [first if c == 0 else known[int(c * len(rows)) - 1].ceil("D") for c in CHECKPOINTS]


def score_season(args) -> list[dict]:
    db, season, sds, n_sims = args
    tables, _ = read_build(db)
    df = match_frame(tables, RETRO_V1)
    configs = {c["model"]: c for c in load_config()["models"]}
    rows = df[df["season"] == season]
    if len(played(rows)) != 380:
        raise SystemExit(f"{season}: {len(played(rows))} results, expected 380")
    teams = sorted(set(rows["home_team_id"]))
    names = dict(zip(rows["home_team_id"], rows["home"], strict=True))
    final = league_table(rows, teams, deductions(rows, season, None))
    place = rank(*(final[:, [k]].astype(float) for k in range(3)), np.random.default_rng(0))[:, 0]
    out = []
    for share, at in zip(CHECKPOINTS, checkpoint_times(rows), strict=True):
        train = available_before(df, at)
        done = rows[rows["fixture_id"].isin(train["fixture_id"])]
        left = rows[~rows["fixture_id"].isin(train["fixture_id"])]
        runs = [("naive", 0.0)] + [("dixon_coles", sd) for sd in sds]
        fitted = {m: build_model(configs[m]).fit(train, at) for m in ("naive", "dixon_coles")}
        for name, sd in runs:
            f = simulate(fitted[name], done, left, strength_sd=sd, n_sims=n_sims,
                         adjustments=deductions(rows, season, at))
            cum = np.cumsum(f.positions, axis=1)[:, :-1]
            seen = place[:, None] <= np.arange(len(teams) - 1)[None]
            rps = ((cum - seen) ** 2).mean(axis=1)
            for i, t in enumerate(teams):
                out.append({"season": season, "checkpoint": share, "model": name, "sd": sd,
                            "team": names[t], "place": int(place[i]) + 1, "rps": rps[i],
                            "champion": f.champion[i], "top_four": f.top_four[i],
                            "relegated": f.relegated[i], "mean_points": f.mean_points[i],
                            "points": int(final[i, 0]), "lo": f.points_range[i, 0],
                            "hi": f.points_range[i, 1]})
    return out


def observed(d: pd.DataFrame) -> dict[str, np.ndarray]:
    p = d["place"].to_numpy()
    return {"champion": p == 1, "top_four": p <= TOP, "relegated": p > 20 - BOTTOM}


def summary(d: pd.DataFrame) -> dict:
    obs = observed(d)
    out = {"rps": d["rps"].mean(), "points_error": (d["mean_points"] - d["points"]).abs().mean(),
           "points_80": ((d["points"] >= d["lo"]) & (d["points"] <= d["hi"])).mean()}
    for e in EVENTS:
        out[f"brier_{e}"] = ((d[e] - obs[e]) ** 2).mean()
    return {k: round(float(v), 4) for k, v in out.items()}


def season_interval(a: pd.DataFrame, b: pd.DataFrame, n_boot: int = 2000) -> list[float]:
    """95% interval of the mean difference in position score, resampling whole seasons."""
    d = a.groupby("season")["rps"].mean() - b.groupby("season")["rps"].mean()
    rng = np.random.default_rng(1)
    means = d.to_numpy()[rng.integers(0, len(d), (n_boot, len(d)))].mean(axis=1)
    return [round(float(x), 4) for x in np.percentile(means, [2.5, 97.5])]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--n-sims", type=int, default=10_000)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--validation", action="store_true", help="score the frozen value")
    ap.add_argument("--out", type=Path, default=Path("data/reports/season_backtest.json"))
    args = ap.parse_args()
    seasons, sds = (VALIDATION, (STRENGTH_SD,)) if args.validation else (DEV, GRID)
    jobs = [(args.data_dir / DB_NAME, s, sds, args.n_sims) for s in seasons]
    with ProcessPoolExecutor(args.workers) as pool:
        d = pd.DataFrame([r for rows in pool.map(score_season, jobs) for r in rows])
    base = d[d["model"] == "naive"]
    report = {"seasons": [seasons[0], seasons[-1]], "n_sims": args.n_sims, "naive": summary(base)}
    for sd in sds:
        report[f"dixon_coles_sd_{sd}"] = summary(d[(d["model"] != "naive") & (d["sd"] == sd)])
    best = min(sds, key=lambda s: report[f"dixon_coles_sd_{s}"]["rps"])
    chosen = d[(d["model"] != "naive") & (d["sd"] == best)]
    report["chosen_sd"] = best
    report["rps_minus_naive_ci95"] = season_interval(chosen, base)
    report["by_checkpoint"] = {
        str(c): {"naive": summary(base[base["checkpoint"] == c]),
                 "dixon_coles": summary(chosen[chosen["checkpoint"] == c])} for c in CHECKPOINTS}
    obs = observed(chosen)
    report["calibration"] = {e: calibration(chosen[e].to_numpy(), obs[e].astype(float), 5)["table"]
                             for e in EVENTS}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    path = args.out.with_stem(args.out.stem + ("_validation" if args.validation else "_dev"))
    path.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    d.to_csv(path.with_suffix(".csv"), index=False)
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
