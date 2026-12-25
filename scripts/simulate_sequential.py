"""Check the sequential verdict by simulation, on development seasons (docs/sequential_verdict.md).

1. False alarms: real development forecasts, invented results drawn so that neither model is better
   on any match, and a look every ten matches. Counts how often each kind of interval ever claims
   a difference.
2. Power: real development forecasts and results, whole weeks resampled, to see how many matches the
   interval typically needs.

Rebuilding the forecasts is slow (23 minutes with two processes on a busy machine), so they are
kept in --cache. The rest takes seconds.

Usage: uv run python scripts/simulate_sequential.py --data-dir data --cache /tmp/dev_forecasts.pkl
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from notadegen.availability import RETRO_V1
from notadegen.cli import load_tables
from notadegen.evaluation.metrics import _blocks, outcome_index
from notadegen.evaluation.protocol import ROOT, SPLITS, load_config
from notadegen.evaluation.sequential import (
    ALPHA,
    MIN_MATCHES,
    PRIMARY,
    STEP,
    confidence_sequence,
    possible_differences,
)
from notadegen.evaluation.walkforward import walk_forward
from notadegen.matches import match_frame

SEASONS = [s for s in SPLITS["dev"] if s >= "2009/10"]
P = ["p_home", "p_draw", "p_away"]
SEED = 20261224
CHUNK = 250


def forecast_season(job: tuple[pd.DataFrame, str]) -> pd.DataFrame:
    df, season = job
    models = [c for c in load_config()["models"] if c["model"] in ("naive", "dixon_coles")]
    models += load_config(ROOT / "config" / "models_v4_average_candidate.json")["models"]
    return walk_forward(df, models, [season])


def development_forecasts(data_dir: str, cache: Path) -> pd.DataFrame:
    if cache.exists():
        pred = pd.read_pickle(cache)
    else:
        df = match_frame(load_tables(argparse.Namespace(data_dir=data_dir)), RETRO_V1)
        df = df[df["season"] <= max(SEASONS)]
        with ProcessPoolExecutor(2) as pool:
            pred = pd.concat(pool.map(forecast_season, [(df, s) for s in SEASONS]))
        pred.to_pickle(cache)
    if set(pred["season"]) - set(SPLITS["dev"]):
        raise SystemExit("only development seasons may be used here")
    if pred["abstained"].any():
        raise SystemExit("a model abstained; the comparison would not be paired")
    return pred


def equal_skill(p: np.ndarray, q: np.ndarray, d: np.ndarray) -> np.ndarray:
    """True probabilities, between the two forecasts, that give an expected difference of zero."""
    at_p, at_q = (p * d).sum(axis=1), (q * d).sum(axis=1)  # p is better under p, q under q
    gap = at_q - at_p
    w = np.divide(-at_p, gap, out=np.full(len(p), 0.5), where=gap > 1e-15)
    return p + w[:, None] * (q - p)


def ordinary(diff: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(mean, half-width) of the usual 95% interval for independent matches, after each match."""
    t = np.arange(1, diff.shape[1] + 1)
    mean = np.cumsum(diff, axis=1) / t
    var = np.cumsum(diff**2, axis=1) / t - mean**2
    return mean, 1.96 * np.sqrt(np.maximum(var, 0) / np.maximum(t - 1, 1))


def false_alarms(d, r, c, *, n_matches: int, reps: int, rng) -> dict[str, float]:
    looks = np.arange(STEP, n_matches + 1, STEP) - 1
    from_100, from_80 = looks[looks >= MIN_MATCHES - 1], looks[looks >= 79]
    width = np.ptp(d, axis=1)
    cut = np.cumsum(r, axis=1)[:, :2]
    hits = dict.fromkeys(("published (97.5%), from 100", "same at 95%, every match from 1",
                          "ordinary 95%, from 80", "ordinary 95%, last look only"), 0)
    for start in range(0, reps, CHUNK):
        i = rng.integers(0, len(d), size=(min(CHUNK, reps - start), n_matches))
        y = (rng.random(i.shape)[..., None] > cut[i]).sum(axis=2)
        x = d[i, y]
        m, h = confidence_sequence(x, width[i], alpha=ALPHA, v_opt=c.v_opt)
        m5, h5 = confidence_sequence(x, width[i], alpha=0.05, v_opt=c.v_opt)
        mo, ho = ordinary(x)
        for name, wrong in zip(hits, (
                (np.abs(m) > h)[:, from_100].any(axis=1), (np.abs(m5) > h5).any(axis=1),
                (np.abs(mo) > ho)[:, from_80].any(axis=1), (np.abs(mo) > ho)[:, -1]),
                strict=True):
            hits[name] += int(wrong.sum())
    return {k: v / reps for k, v in hits.items()}


def first_claims(x, width, weeks, c, *, n_matches: int, reps: int, rng) -> np.ndarray:
    """Matches needed until the interval lies below zero (inf if never), resampling weeks."""
    groups = [np.flatnonzero(weeks == w) for w in np.unique(weeks)]
    out = np.full(reps, np.inf)
    looks = np.arange(MIN_MATCHES, n_matches + 1, STEP) - 1
    for k in range(reps):
        need = rng.integers(0, len(groups), size=n_matches)  # every week has at least one match
        i = np.concatenate([groups[g] for g in need])[:n_matches]
        m, h = confidence_sequence(x[i], width[i], alpha=ALPHA, v_opt=c.v_opt)
        won = np.flatnonzero((m + h)[looks] < 0)
        if len(won):
            out[k] = looks[won[0]] + 1
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--cache", type=Path, required=True)
    ap.add_argument("--reps", type=int, default=4000)
    args = ap.parse_args()
    pred = development_forecasts(args.data_dir, args.cache)
    meta = (pred.drop_duplicates("fixture_id").sort_values(["kickoff_utc", "fixture_id"])
            .set_index("fixture_id"))
    probs = {m: g.set_index("fixture_id").loc[meta.index, P].to_numpy()
             for m, g in pred.groupby("model")}
    y = outcome_index(meta["fthg"].to_numpy(), meta["ftag"].to_numpy())
    weeks = _blocks(meta["kickoff_utc"])
    rng = np.random.default_rng(SEED)
    print(f"{SEASONS[0]}-{SEASONS[-1]}, {len(meta)} matches, {args.reps} repetitions")
    for c in PRIMARY:
        p, q = probs[c.model[0]], probs[c.reference[0]]
        d = possible_differences(p, q)
        x, width = d[np.arange(len(d)), y], np.ptp(d, axis=1)
        print(f"\n{c.label}: mean difference {x.mean():+.4f}, variance {x.var():.5f}, variance "
              f"factor {(width**2).mean() / 4:.5f} a match, "
              f"{380 * (width**2).mean() / 4:.2f} a season")
        for n in (380, 1000):
            print(f"  false alarms within {n} matches, no true difference:")
            for k, v in false_alarms(d, equal_skill(p, q, d), c, n_matches=n, reps=args.reps,
                                     rng=rng).items():
                print(f"    {k:36s} {v:.4f}")
        _, h = confidence_sequence(np.zeros(len(d)), np.full(len(d), np.sqrt((width**2).mean())),
                                   alpha=ALPHA, v_opt=c.v_opt)
        print("  typical half-width:", {n: round(float(h[n - 1]), 4)
                                        for n in (100, 210, 380, 1000, 3800)})
        first = first_claims(x, width, weeks, c, n_matches=5000, reps=500, rng=rng)
        print("  claims a gain within:", {n: float(np.mean(first <= n))
                                          for n in (100, 210, 380, 590, 1000, 2000, 5000)},
              "median matches", float(np.median(first)))


if __name__ == "__main__":
    main()
