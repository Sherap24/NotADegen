"""Model comparisons that stay valid however often anyone looks (docs/sequential_verdict.md).

An ordinary 95% interval is only right if it is read once. The public record is rescored every
hour, so it needs a confidence sequence: intervals that all hold at the same time.

Let d_i be the log loss of the model minus that of the reference on match i, and let G_{i-1} hold
both forecasts for match i and the results of the matches before it in the fixed order. The target
after t matches is D_t = (1/t) * sum of E[d_i | G_{i-1}]. Given the two forecasts, d_i can take
only three known values. So its range w_i is known before kickoff, and by Hoeffding's lemma
d_i - E[d_i | G_{i-1}] is sub-Gaussian with variance factor w_i^2 / 4, with no clipping. With
V_t = sum of w_i^2 / 4, the two-sided normal mixture gives, with probability at least 1 - alpha,

    |mean(d_1..d_t) - D_t| <= sqrt((V_t + rho) * log((V_t + rho) / (alpha^2 * rho))) / t

for every t at once. This is the Hoeffding-style confidence sequence of Choe & Ramdas, "Comparing
Sequential Forecasters" (Theorem 1, boundary in Eq. 17), with the constant variance factor replaced
by the per-match one. The docs give the short proof.

Everything in capitals below was fixed on 2026-12-24, before any public forecast was scored.
Reporting only: nothing here changes a forecast, the ledger or the v4 promotion rule.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.special import lambertw

from notadegen.evaluation.metrics import outcome_index

DECLARED = "2026-12-24"
COMPETITION = "PL"
HORIZON = "T-24h"  # the other two windows are views of the same matches and are never pooled in
SCORE = "logloss_1x2"
FAMILY_ALPHA = 0.05  # chance that any interval of any primary comparison is ever wrong
MIN_MATCHES = 100  # nothing is shown before this
STEP = 10  # then the interval moves only at every tenth match, so no single result shows
P_COLS = ("p_home", "p_draw", "p_away")
AHEAD, BEHIND, EARLY = "ahead", "behind", "too early to say"


@dataclass(frozen=True)
class Comparison:
    label: str
    model: tuple[str, str]  # (model, model_version)
    reference: tuple[str, str]
    v_opt: float  # V_t at which the interval is tightest: about one season of development matches


PRIMARY = (
    Comparison("Dixon-Coles v1 against the league average", ("dixon_coles", "baseline_v1"),
               ("naive", "baseline_v1"), 110.0),
    Comparison("v4 average (trial) against Dixon-Coles v1", ("average", "candidate_v4_average"),
               ("dixon_coles", "baseline_v1"), 2.4),
)
ALPHA = FAMILY_ALPHA / len(PRIMARY)


# --- statistics -----------------------------------------------------------------------------------
def possible_differences(p: np.ndarray, q: np.ndarray) -> np.ndarray:
    """Log loss of ``p`` minus log loss of ``q`` if each outcome happened, one row per match."""
    p, q = np.asarray(p, float), np.asarray(q, float)
    if not ((p > 0) & (p <= 1) & (q > 0) & (q <= 1)).all():
        raise ValueError("log loss differences are bounded only for probabilities above zero")
    return np.log(q) - np.log(p)


def mixture_rho(v_opt: float, alpha: float) -> float:
    """Mixture parameter that makes the boundary tightest at intrinsic time ``v_opt``."""
    return float(v_opt / (-lambertw(-alpha**2 / math.e, -1).real - 1))


def boundary(v: np.ndarray, alpha: float, rho: float) -> np.ndarray:
    """Two-sided normal mixture boundary for a sum with accumulated variance factor ``v``."""
    v = np.asarray(v, float)
    return np.sqrt((v + rho) * np.log((v + rho) / (alpha**2 * rho)))


def confidence_sequence(diff: np.ndarray, width: np.ndarray, *, alpha: float,
                        v_opt: float) -> tuple[np.ndarray, np.ndarray]:
    """(running mean, half-width) after each match. ``width`` is each match's largest minus
    smallest possible difference, known before kickoff. Works along the last axis."""
    diff, width = np.asarray(diff, float), np.asarray(width, float)
    t = np.arange(1, diff.shape[-1] + 1)
    v = np.cumsum(width**2, axis=-1) / 4
    return np.cumsum(diff, axis=-1) / t, boundary(v, alpha, mixture_rho(v_opt, alpha)) / t


# --- which matches, in which order ----------------------------------------------------------------
def eligible(forecasts: pd.DataFrame, c: Comparison) -> pd.DataFrame:
    """Pairs that count, in kickoff order. Decided only by what was recorded before kickoff: both
    models forecast the match, in the same run, in the primary window. Code versions are pooled."""
    f = forecasts
    if f.empty:
        return f
    f = f[(f["competition"] == COMPETITION) & (f["horizon"] == HORIZON)
          & ~f["abstained"].astype(bool) & (f["recorded_at_utc"] < f["kickoff_utc"])
          & (f["forecast_time_utc"] < f["kickoff_utc"])]
    if f.empty:
        return f
    f = f[(f[list(P_COLS)] > 0).all(axis=1)]
    key = ["fixture_id", "kickoff_utc", "forecast_time_utc"]
    a, b = (f[(f["model"] == m) & (f["model_version"] == v)][[*key, *P_COLS]]
            for m, v in (c.model, c.reference))
    pairs = a.merge(b, on=key, suffixes=("", "_ref"), validate="one_to_one")
    return pairs.sort_values(["kickoff_utc", "fixture_id"], ignore_index=True)


def finished_in_order(pairs: pd.DataFrame, outcomes: dict[str, dict], fixtures: pd.DataFrame,
                      now: pd.Timestamp) -> pd.DataFrame:
    """The finished matches up to the first one still without a result. A late result holds up
    everything after it, so it can never be slotted in behind matches already counted. A match
    that was called off or moved is dropped; its new date needs new forecasts."""
    state = fixtures.drop_duplicates("fixture_id").set_index("fixture_id")
    rows, goals = [], []
    for i, (fid, kickoff) in enumerate(zip(pairs["fixture_id"], pairs["kickoff_utc"],
                                           strict=True)):
        if kickoff >= now:
            break
        o = outcomes.get(fid)
        if o is not None and pd.Timestamp(o["kickoff_utc"]) == kickoff:
            rows.append(i)
            goals.append((o["fthg"], o["ftag"]))
            continue
        if fid in state.index:
            s = state.loc[fid]
            if s["kickoff_utc"] != kickoff or s["status"] in ("postponed", "cancelled"):
                continue
        break
    out = pairs.iloc[rows].copy()
    out[["fthg", "ftag"]] = np.array(goals, dtype=int).reshape(-1, 2)
    return out


# --- published summary ----------------------------------------------------------------------------
def verdict(low: float, high: float) -> str:
    """Lower log loss is better, so an interval entirely below zero favours the model."""
    return AHEAD if high < 0 else BEHIND if low > 0 else EARLY


def compare(done: pd.DataFrame, c: Comparison) -> dict:
    """What is published for one comparison. Only the mean, rounded and at every tenth match,
    depends on results; the width comes from the forecasts alone."""
    out = {"comparison": c.label, "model": "@".join(c.model), "reference": "@".join(c.reference),
           "matches": len(done), "matches_used": 0, "verdict": EARLY}
    n = len(done) // STEP * STEP
    if n < MIN_MATCHES:
        return out
    done = done.iloc[:n]
    d = possible_differences(done[list(P_COLS)], done[[f"{k}_ref" for k in P_COLS]])
    y = outcome_index(done["fthg"].to_numpy(), done["ftag"].to_numpy())
    mean, half = confidence_sequence(d[np.arange(n), y], np.ptp(d, axis=1), alpha=ALPHA,
                                     v_opt=c.v_opt)
    centre = round(float(mean[-1]), 3)
    reach = float(half[-1]) + 0.0005  # covers the rounding of the mean
    low = math.floor((centre - reach) * 1000) / 1000
    high = math.ceil((centre + reach) * 1000) / 1000
    return {**out, "matches_used": n, "mean": centre, "interval": [low, high],
            "verdict": verdict(low, high)}


def sequential_summary(ledger, fixtures: pd.DataFrame, now) -> dict:
    """Both primary comparisons. ``ledger`` is the temporary copy that holds the results."""
    forecasts, outcomes = ledger.forecasts(), ledger.outcomes()
    results = []
    for c in PRIMARY:
        pairs = eligible(forecasts, c)
        done = pairs if pairs.empty else finished_in_order(pairs, outcomes, fixtures,
                                                           pd.Timestamp(now))
        results.append(compare(done, c))
    return {"declared": DECLARED, "horizon": HORIZON, "score": SCORE,
            "family_alpha": FAMILY_ALPHA, "alpha_each": ALPHA, "min_matches": MIN_MATCHES,
            "step": STEP, "comparisons": results}


def verdict_lines(summary: dict | None) -> list[str]:
    """README section."""
    if not summary:
        return []
    lines = ["", "## Verdict so far", "",
             "These intervals stay valid however often you look. The questions and settings were "
             f"fixed on {summary['declared']}, before any match here was scored.", "",
             "| Question | Matches used | Log loss difference | Verdict |",
             "| --- | --- | --- | --- |"]
    for r in summary["comparisons"]:
        if "interval" in r:
            lo, hi = r["interval"]
            diff, used = f"{r['mean']:+.3f} [{lo:+.3f}, {hi:+.3f}]", str(r["matches_used"])
        else:
            diff = f"shown from {summary['min_matches']} matches"
            used = f"{r['matches']} finished"
        lines.append(f"| {r['comparison']} | {used} | {diff} | **{r['verdict']}** |")
    lines += ["", "\"Ahead\" means a lower average log loss over the matches so far, beyond what "
              "luck explains. It says nothing about future matches. \"Too early to say\" does not "
              "mean the models are equal. The chance that either row is ever wrong is at most "
              f"{summary['family_alpha']:.0%}. Uses the {summary['horizon']} window only and "
              f"updates every {summary['step']} matches. Method: `docs/sequential_verdict.md` on "
              "the main branch."]
    return lines
