"""Check match importance on past Premier League seasons (docs/match_importance.md).

Rules fixed before the first run:

* Seasons 2005/06 to 2022/23. Nothing is tuned here: the simulator's settings were chosen before.
  2023/24 and 2024/25 are then scored once with ``--validation``. 2025/26 and later are not used.
* Ten checkpoints a season: when 10%, 20%, ... 90% of matches have been played, and the morning of
  the final day. Only results and points deductions known then are used. At each one the next ten
  matches by date are scored. 10,000 simulated seasons, one seed.

1. Main test, size of the swings. For the two clubs of each match and each outcome (title, top
   four, relegation), take the change the simulator announced for the result that then happened:
   chance with that result minus chance before the match. Regress what happened minus the chance
   before the match on it, through the origin. A slope of 1 means swings of the right size, 0 means
   they say nothing, below 1 too large. Pass: the 95% interval contains 1 and not 0. Intervals
   resample whole seasons. The slope is repeated with chances sorted by simulated result.
2. The headline number. In the real final table, change only that match's result, with scores drawn
   as in the simulator, and see whether the champion, top four or relegated clubs change. Compare
   with the forecast share, in bands. The mean squared error is compared with giving every match
   the average real share of its checkpoint (which uses the answers, so it favours the baseline).
3. When it said "with this result, 40%", did it happen 40% of the time? Same club rows as test 1,
   only where winning instead of losing moves the chance by at least 5 points, against the chance
   before the match. Knowing one more result helps on average, so beating it is expected.

``--noise`` instead repeats three dates with 20 seeds: is the spread as large as the reported
standard error, and do two matches with different ranks ever swap places?
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
from backtest_season import DEV, VALIDATION, deductions

from notadegen.availability import RETRO_V1
from notadegen.evaluation.metrics import calibration
from notadegen.evaluation.protocol import load_config
from notadegen.importance import OUTCOMES, importance, match_importance, ranked
from notadegen.matches import available_before, match_frame, played
from notadegen.models import build_model
from notadegen.season import BOTTOM, TOP, league_table, play_out, rank
from notadegen.store import DB_NAME, read_build

SHARES = tuple(round(k / 10, 1) for k in range(1, 10))
BIG_SWING = 0.05
NOISE_AT = (("2011/12", 0.3), ("2015/16", 0.6), ("2021/22", 0.9))


def seasons_at(db: Path, season: str, shares):
    """(share, model, played, left with the next matches first, deductions, all rows)"""
    df = match_frame(read_build(db)[0], RETRO_V1)
    rows = df[df["season"] == season]
    if len(played(rows)) != 380:
        raise SystemExit(f"{season}: {len(played(rows))} results, expected 380")
    cfg = next(c for c in load_config()["models"] if c["model"] == "dixon_coles")
    known = rows["result_available_utc"].sort_values().reset_index(drop=True)
    for share in shares:
        at = pd.Timestamp(rows["kickoff_date_local"].max(), tz="UTC") if share == 1 \
            else known[int(share * 380) - 1].ceil("D")
        train = available_before(df, at)
        done = rows[rows["fixture_id"].isin(train["fixture_id"])]
        left = rows[~rows["fixture_id"].isin(train["fixture_id"])]
        left = left.sort_values(["kickoff_date_local", "fixture_id"])
        yield (share, build_model(cfg).fit(train, at), done, left, deductions(rows, season, at),
               rows)


def score_season(args) -> tuple[list[dict], list[dict]]:
    db, season, n_sims = args
    clubs, matches = [], []
    for share, model, done, left, changes, rows in seasons_at(db, season, (*SHARES, 1.0)):
        sims = play_out(model, done, left, adjustments=changes, n_sims=n_sims,
                        keep=range(min(10, len(left))))
        ids = sims.team_ids
        table = league_table(rows, ids, deductions(rows, season, None))
        place = rank(*(table[:, [k]].astype(float) for k in range(3)),
                     np.random.default_rng(0))[:, 0]
        real = np.stack([place == 0, place < TOP, place >= len(ids) - BOTTOM], axis=1)
        goals = left[["fthg", "ftag"]].to_numpy(int)
        # The season as it really ended, once per simulated season, so the same function applies.
        truth = replace(
            sims, rng=np.random.default_rng(1),
            points=np.repeat(table[:, [0]], n_sims, 1), diff=np.repeat(table[:, [1]], n_sims, 1),
            goals=np.repeat(table[:, [2]], n_sims, 1),
            kept={k: (h, a, np.full(n_sims, goals[k, 0]), np.full(n_sims, goals[k, 1]), src)
                  for k, (h, a, _, _, src) in sims.kept.items()})
        for m, t in zip(match_importance(sims), match_importance(truth), strict=True):
            x, y = goals[m.fixture]
            r = 0 if x > y else 1 if x == y else 2
            key = {"season": season, "checkpoint": share, "match": m.fixture}
            matches.append({**key, "share": m.decides, "real": t.decides})
            for i in (m.home, m.away):
                for o, name in enumerate(OUTCOMES):
                    c = m.chances[i, :, o]
                    clubs.append({**key, "outcome": name, "before": m.now[i, o], "given": c[r],
                                  "sorted": m.sorted_chances[i, r, o],
                                  "swing": abs(c[0] - c[2]), "happened": float(real[i, o])})
    return clubs, matches


def interval(d: pd.DataFrame, stat, n_boot: int = 2000) -> list[float]:
    """[estimate, low, high] of a ratio of sums, resampling whole seasons. ``stat`` gives the two
    summed columns."""
    top, bottom = stat(d)
    s = pd.DataFrame({"s": d["season"], "t": top, "b": bottom}).groupby("s").sum().to_numpy()
    draw = s[np.random.default_rng(1).integers(0, len(s), (n_boot, len(s)))].sum(axis=1)
    lo, hi = np.percentile(draw[:, 0] / draw[:, 1], [2.5, 97.5])
    return [round(float(v), 4) for v in (s[:, 0].sum() / s[:, 1].sum(), lo, hi)]


def report(clubs: pd.DataFrame, matches: pd.DataFrame) -> dict:
    def slope(col):
        return lambda d: ((d["happened"] - d["before"]) * (d[col] - d["before"]),
                          (d[col] - d["before"]) ** 2)

    out: dict = {"club_rows": len(clubs), "matches": len(matches)}
    out["slope"] = interval(clubs, slope("given"))
    out["slope_by_outcome"] = {o: interval(clubs[clubs["outcome"] == o], slope("given"))
                               for o in OUTCOMES}
    seen = clubs[clubs["sorted"].notna()]
    out["slope_sorted_by_result"] = interval(seen, slope("sorted"))
    # Size gap between the two ways of computing a chance, where the match matters.
    big = seen[seen["swing"] >= BIG_SWING]
    out["sorted_change_over_swapped_change"] = round(float(
        (big["sorted"] - big["before"]).abs().sum()
        / (big["given"] - big["before"]).abs().sum()), 3)

    avg = matches.groupby("checkpoint")["real"].transform("mean")
    out["share"] = {"forecast": round(matches["share"].mean(), 4),
                    "real": round(matches["real"].mean(), 4),
                    "bands": bands(matches["share"], matches["real"]),
                    "difference": interval(matches, lambda d: (  # added after the first run
                        d["share"] - d["real"], pd.Series(1.0, d.index))),
                    "mse": round(((matches["share"] - matches["real"]) ** 2).mean(), 4),
                    "mse_checkpoint_average": round(((avg - matches["real"]) ** 2).mean(), 4),
                    "mse_difference": interval(matches, lambda d: (
                        (d["share"] - d["real"]) ** 2 - (avg[d.index] - d["real"]) ** 2,
                        pd.Series(1.0, d.index))),
                    "by_checkpoint": matches.groupby("checkpoint")[["share", "real"]].mean()
                    .round(3).to_dict("index")}
    big = clubs[clubs["swing"] >= BIG_SWING]
    out["with_this_result"] = {
        "rows": len(big), "brier_before": round(((big["before"] - big["happened"]) ** 2).mean(), 4),
        "brier_given": round(((big["given"] - big["happened"]) ** 2).mean(), 4),
        "brier_difference": interval(big, lambda d: (
            (d["given"] - d["happened"]) ** 2 - (d["before"] - d["happened"]) ** 2,
            pd.Series(1.0, d.index))),
        "table": calibration(big["given"].to_numpy(), big["happened"].to_numpy(), 5)["table"]}
    return out


def bands(p: pd.Series, real: pd.Series) -> list[dict]:
    cut = pd.cut(p, [-1, 0.01, 0.05, 0.1, 0.2, 0.4, 1])
    g = pd.DataFrame({"p": p, "real": real}).groupby(cut, observed=True)
    return [{"band": f"{max(k.left, 0):.0%} to {k.right:.0%}", "matches": len(d),
             "forecast": round(d["p"].mean(), 3), "real": round(d["real"].mean(), 3)}
            for k, d in g]


def noise(args) -> dict:
    db, season, share, n_sims = args
    ((_, model, done, left, changes, _),) = seasons_at(db, season, (share,))
    runs = [ranked(importance(model, done, left, range(10), adjustments=changes, n_sims=n_sims,
                              seed=s)[1]) for s in range(20)]
    value = np.array([[m.decides for _, m in sorted(r, key=lambda e: e[1].fixture)] for r in runs])
    se = np.array([[m.standard_error for _, m in sorted(r, key=lambda e: e[1].fixture)]
                   for r in runs])
    places = [{m.fixture: k if k else 99 for k, m in r} for r in runs]
    apart = swapped = by_order = 0
    for a, b in combinations(places, 2):
        for i, j in combinations(range(10), 2):
            if a[i] != a[j] and b[i] != b[j]:
                apart += 1
                swapped += (a[i] < a[j]) != (b[i] < b[j])
    for a, b in combinations(value, 2):
        by_order += sum((a[i] < a[j]) != (b[i] < b[j]) for i, j in combinations(range(10), 2))
    return {"season": season, "checkpoint": share, "largest_share": round(value.max(), 3),
            "sd_across_seeds_max": round(value.std(axis=0, ddof=1).max(), 4),
            "reported_se_max": round(se.max(), 4),
            "pairs_ranked_apart_twice": apart, "swapped": int(swapped),
            "swapped_if_ranked_by_raw_order": int(by_order)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", type=Path, default=Path("data"))
    ap.add_argument("--n-sims", type=int, default=10_000)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--validation", action="store_true", help="score 2023/24 and 2024/25")
    ap.add_argument("--noise", action="store_true", help="repeat three dates with 20 seeds")
    ap.add_argument("--out", type=Path, default=Path("data/reports/importance_backtest.json"))
    args = ap.parse_args()
    db = args.data_dir / DB_NAME
    with ProcessPoolExecutor(args.workers) as pool:
        if args.noise:
            out, kind = list(pool.map(noise, [(db, *w, args.n_sims) for w in NOISE_AT])), "noise"
        else:
            kind = "validation" if args.validation else "dev"
            jobs = [(db, s, args.n_sims) for s in (VALIDATION if args.validation else DEV)]
            parts = list(pool.map(score_season, jobs))
            out = report(*(pd.DataFrame([r for p in parts for r in p[k]]) for k in range(2)))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.with_stem(f"{args.out.stem}_{kind}").write_text(
        json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
