"""Price combinations of soccer contracts (docs/combos.md).

A combo pays $1 if every leg happens. Legs from one match are read off one score grid, so their
correlation is exact under that grid. Legs from different matches are multiplied.

The grid is our own forecast moved as little as possible (minimum relative entropy) until it agrees
with bookmakers' chances for the result and total goals. The market sets how likely each side is;
our grid only supplies how legs of one match go together. The answer is the most to pay. Comparing
it with an exchange's price is left to the reader.

Nothing here places orders or suggests how much to risk. News is never a numerical input.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from datetime import datetime, timedelta
from itertools import combinations

import numpy as np
from scipy.optimize import minimize

from notadegen.models.base import MAX_GOALS, poisson_matrix

FEE_RATE = 0.07  # Kalshi's published general taker fee: rate * price * (1 - price)
FEE_CONTRACTS = 100  # the fee is rounded up to a cent on the order; quoted here for 100 contracts
MAX_PRICE_AGE = timedelta(minutes=30)
MAX_ANCHOR_ERROR = 0.02  # legs that no score grid can match this closely: abstain
SAFETY = 0.02  # taken off every chance for mistakes in the grid; a judgement, see docs/combos.md
N_CHECK = 400_000
LEGS = ("home", "draw", "away", "over_1.5", "over_2.5", "over_3.5", "over_4.5", "under_2.5",
        "under_3.5", "btts_yes", "btts_no")

_G = np.arange(MAX_GOALS + 1)
_H, _A = np.meshgrid(_G, _G, indexing="ij")
_FIXED = {
    "home": _H > _A, "draw": _H == _A, "away": _H < _A,
    "btts_yes": (_H > 0) & (_A > 0), "btts_no": (_H == 0) | (_A == 0),
}
_LINE = re.compile(r"(home_|away_|)(over|under)_(\d+\.5)")
_SPREAD = re.compile(r"(home|away)_by_over_(\d+\.5)")


class ComboError(ValueError):
    """The input cannot be priced (callers abstain and show the reason)."""


def leg_mask(leg: str) -> np.ndarray:
    """The final scores (90 minutes plus stoppage time) for which a leg pays."""
    if leg in _FIXED:
        return _FIXED[leg]
    if m := _LINE.fullmatch(leg):
        goals = {"home_": _H, "away_": _A, "": _H + _A}[m[1]]
        return goals > float(m[3]) if m[2] == "over" else goals < float(m[3])
    if m := _SPREAD.fullmatch(leg):
        return (_H - _A if m[1] == "home" else _A - _H) > float(m[2])
    raise ComboError(f"cannot price leg {leg!r}: only full-time result, goals, team goals, "
                     "winning margin and both teams to score")


def fee(price: float, contracts: int = FEE_CONTRACTS) -> float:
    """Taker fee per contract, in dollars."""
    cents = FEE_RATE * contracts * price * (1 - price) * 100
    return math.ceil(round(cents, 6)) / 100 / contracts


def highest_price(value: float) -> float:
    """Highest whole-cent price at which price plus fee does not exceed ``value`` (0 if none)."""
    return max((c / 100 for c in range(1, 100) if c / 100 + fee(c / 100) <= value + 1e-12),
               default=0.0)


def tilt(grid: np.ndarray, targets: dict[str, float]) -> np.ndarray:
    """The grid closest to ``grid`` (relative entropy) whose leg probabilities equal ``targets``."""
    if not targets:
        return grid
    masks = np.array([leg_mask(leg).ravel() for leg in targets], float)
    want = np.array(list(targets.values()), float)
    if np.any(want <= 0) or np.any(want >= 1):
        raise ComboError("chances must be between 0 and 1")
    base = np.log(np.clip(grid.ravel(), 1e-300, None))

    def dual(theta):
        z = base + theta @ masks
        top = z.max()
        p = np.exp(z - top)
        total = p.sum()
        p /= total
        # the small ridge keeps redundant legs (home, draw and away) from drifting
        return (top + np.log(total) - theta @ want + 5e-7 * theta @ theta,
                masks @ p - want + 1e-6 * theta)

    theta = minimize(dual, np.zeros(len(want)), jac=True, method="BFGS",
                     options={"gtol": 1e-7, "maxiter": 500}).x
    z = base + theta @ masks
    p = np.exp(z - z.max())
    p /= p.sum()
    error = np.abs(masks @ p - want)
    if not np.all(np.isfinite(p)) or error.max() > MAX_ANCHOR_ERROR:
        worst = list(targets)[int(np.nanargmax(error))]
        raise ComboError(f"the chances contradict each other (worst: {worst}, off by "
                         f"{np.nanmax(error):.3f})")
    return p.reshape(grid.shape)


def base_grid(goals: Iterable[float], p_1x2: Iterable[float] | None = None) -> np.ndarray:
    """Score grid from published expected goals, matched to the published win/draw/loss forecast."""
    lam_h, lam_a = (np.array([float(g)]) for g in goals)
    grid = poisson_matrix(lam_h, lam_a)[0]
    if p_1x2 is None:
        return grid
    p = np.array(list(p_1x2), float)
    return tilt(grid, dict(zip(("home", "draw", "away"), p / p.sum(), strict=True)))


def market_targets(prices: dict[str, dict]) -> dict[str, float]:
    """The bookmakers' average chance per leg. The result scaled to add up to 1."""
    out = {}
    for leg, q in prices.items():
        leg_mask(leg)
        low, mid, high = float(q["low"]), float(q["mid"]), float(q["high"])
        if not 0 < low <= mid <= high < 1:
            raise ComboError(f"{leg}: need 0 < low <= mid <= high < 1")
        out[leg] = mid
    result = ("home", "draw", "away")
    if not all(leg in out for leg in result):
        raise ComboError("no complete win, draw and loss chances")
    if not any(leg.startswith("over_") for leg in out):
        raise ComboError("no total goals chance")
    total = sum(out[leg] for leg in result)
    if not 0.98 <= total <= 1.02:
        raise ComboError(f"win, draw and loss chances add up to {total:.2f}")
    return {leg: p / total if leg in result else p for leg, p in out.items()}


def joint(grid: np.ndarray, legs: Iterable[str]) -> float:
    mask = np.ones(grid.shape, bool)
    for leg in legs:
        mask &= leg_mask(leg)
    return float(grid[mask].sum())


def price_combo(legs: list[dict], matches: dict[str, dict]) -> dict:
    """``legs`` are ``{"match": id, "leg": name}``; ``matches`` come from ``prepare``."""
    if len(legs) < 2:
        raise ComboError("a combo needs at least two legs")
    if len({(x["match"], x["leg"]) for x in legs}) != len(legs):
        raise ComboError("the same leg appears twice")
    by_match: dict[str, list[str]] = {}
    for x in legs:
        if x["match"] not in matches:
            raise ComboError(f"unknown match {x['match']!r}")
        by_match.setdefault(x["match"], []).append(x["leg"])
    model = chance = apart = low = 1.0
    for key, names in by_match.items():
        m = matches[key]
        if m.get("error"):
            raise ComboError(f"{key}: {m['error']}")
        both = joint(m["anchored"], names)
        if both < 1e-9:
            raise ComboError(f"{key}: these legs cannot all happen")
        model *= joint(m["model"], names)
        chance *= both
        low *= min(both, *(joint(g, names) for g in m["scenarios"]))
        apart *= math.prod(joint(m["anchored"], [leg]) for leg in names)
    cautious = max(low - SAFETY, 0.0)
    return {"legs": legs, "same_match": any(len(v) > 1 for v in by_match.values()),
            "chance": chance, "model": model, "cautious": cautious, "legs_multiplied": apart,
            "lift": chance / apart, "highest_price": highest_price(cautious)}


def prepare(slate: dict, now: datetime) -> dict[str, dict]:
    """The grids of each match. A match that cannot be used carries ``error`` instead."""
    out = {}
    for m in slate["matches"]:
        entry: dict = {}
        try:
            if m["id"] in out:
                raise ComboError("listed twice")
            if now >= _time(m["kickoff_utc"]):
                raise ComboError("already kicked off")
            if not m.get("prices"):
                raise ComboError("no bookmaker chances")
            age = now - _time(m.get("priced_at_utc"))
            if not timedelta(0) <= age <= MAX_PRICE_AGE:
                raise ComboError(f"bookmaker chances are {age.total_seconds() / 60:.0f} minutes "
                                 f"old, limit {MAX_PRICE_AGE.total_seconds() / 60:.0f}")
            entry["model"] = base_grid(m["goals"], m.get("p_1x2"))
            entry["anchored"] = tilt(entry["model"], market_targets(m["prices"]))
            # one leg at a time at the lowest and highest chance any bookmaker gives it
            entry["scenarios"] = [tilt(entry["anchored"], {leg: q[side]})
                                  for leg, q in m["prices"].items() for side in ("low", "high")]
        except (ComboError, KeyError, TypeError) as exc:
            entry["error"] = f"missing {exc}" if isinstance(exc, KeyError) else str(exc)
        out[m["id"]] = entry
    return out


def _time(text: str | None) -> datetime:
    if not text:
        raise ComboError("missing time")
    t = datetime.fromisoformat(text)
    if t.tzinfo is None:
        raise ComboError(f"time without a zone: {text}")
    return t


def same_match_pairs(matches: dict[str, dict]) -> list[list[dict]]:
    """Pairs of ``LEGS`` from one match that can both happen, neither implying the other. Pairs that
    pay on exactly the same scores are listed once."""
    pairs, seen = [], set()
    for a, b in combinations(LEGS, 2):
        x, y = leg_mask(a), leg_mask(b)
        same = (x & y).tobytes()
        if (x & y).any() and (x & ~y).any() and (y & ~x).any() and same not in seen:
            seen.add(same)
            pairs.append((a, b))
    return [[{"match": key, "leg": a}, {"match": key, "leg": b}]
            for key, m in matches.items() if not m.get("error") for a, b in pairs]


def build_report(slate: dict, now: datetime) -> dict:
    """Price the combos asked for, in the order given, then every same-match pair, strongest link
    between the legs first."""
    matches = prepare(slate, now)
    asked, abstained = [], []
    for c in slate.get("combos", []):
        try:
            asked.append(price_combo(c["legs"], matches))
        except (ComboError, KeyError, TypeError) as exc:
            abstained.append({"legs": c.get("legs"), "reason": str(exc)})
    pairs = sorted((price_combo(legs, matches) for legs in same_match_pairs(matches)),
                   key=lambda r: r["lift"], reverse=True)
    return {
        "made_at_utc": now.isoformat(),
        "combos": asked,
        "pairs": [r for r in pairs if r["highest_price"] > 0],
        "abstained": abstained,
        "skipped_matches": {k: m["error"] for k, m in matches.items() if m.get("error")},
    }


def check_report(slate: dict, report: dict, *, n: int = N_CHECK, seed: int = 1) -> list[str]:
    """Replay each combo by simulating scores instead of adding up the grid, and check the highest
    price again. Returns the problems found."""
    matches = prepare(slate, _time(report["made_at_utc"]))
    rng = np.random.default_rng(seed)
    draws = {}
    for key, m in matches.items():
        if not m.get("error"):
            cells = rng.choice(m["anchored"].size, n, p=m["anchored"].ravel())
            draws[key] = np.divmod(cells, MAX_GOALS + 1)
    problems = []
    for r in [*report["combos"], *report["pairs"]]:
        name = " + ".join(f"{x['match']} {x['leg']}" for x in r["legs"])
        if any(x["match"] not in draws for x in r["legs"]):
            problems.append(f"{name}: match has no usable chances")
            continue
        hit = np.ones(n, bool)
        for x in r["legs"]:
            home, away = draws[x["match"]]
            hit &= leg_mask(x["leg"])[home, away]
        p, top = r["chance"], r["highest_price"]
        if abs(hit.mean() - p) > 5 * math.sqrt(max(p * (1 - p), 1e-6) / n):
            problems.append(f"{name}: simulated {hit.mean():.4f}, reported {p:.4f}")
        if r["cautious"] > p - SAFETY + 1e-9:
            problems.append(f"{name}: the cautious chance is not {SAFETY:.0%} below the chance")
        if top + FEE_RATE * top * (1 - top) > r["cautious"] + 1e-9:
            problems.append(f"{name}: the highest price leaves no room for the fee")
    return problems
