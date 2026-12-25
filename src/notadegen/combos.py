"""Price combinations of soccer contracts (docs/combos.md).

A combo pays $1 if every leg happens. Legs from one match are read off one score grid, so their
correlation is exact under that grid. Legs from different matches are multiplied.

Two values are always reported:

* ``model``   our own forecast.
* ``anchored``  the same grid, moved as little as possible (minimum relative entropy) so that it
  agrees with the prices of the single legs. The market sets how likely each leg is; our grid only
  supplies how legs of one match go together. Verdicts and ranking use this one.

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

FEE_RATE = 0.07  # Kalshi's general taker fee: rate * price * (1 - price) per contract
FEE_CONTRACTS = 100  # the fee is rounded up to a cent on the order; quoted here for 100 contracts
MAX_PRICE_AGE = timedelta(minutes=30)
MAX_ANCHOR_ERROR = 0.02  # legs that no score grid can match this closely: abstain
N_CHECK = 400_000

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
        raise ComboError("leg prices must be between 0 and 1")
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
        raise ComboError(f"the leg prices contradict each other (worst: {worst}, off by "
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


def _quote(leg: str, q: dict) -> tuple[float, float]:
    bid, ask = float(q["bid"]), float(q["ask"])
    if not 0 <= bid <= ask <= 1 or ask == 0:
        raise ComboError(f"{leg}: need 0 <= bid <= ask <= 1, got {bid} and {ask}")
    return bid, ask


def market_targets(prices: dict[str, dict]) -> dict[str, float]:
    """Middle of bid and ask per leg. A complete win/draw/loss set is scaled to add up to 1."""
    out = {}
    for leg, q in prices.items():
        leg_mask(leg)
        bid, ask = _quote(leg, q)
        out[leg] = (bid + ask) / 2
    result = [leg for leg in ("home", "draw", "away") if leg in out]
    if len(result) == 3:
        total = sum(out[leg] for leg in result)
        if not 0.9 <= total <= 1.1:
            raise ComboError(f"home, draw and away prices add up to {total:.2f}, expected about 1")
        for leg in result:
            out[leg] /= total
    return out


def joint(grid: np.ndarray, legs: Iterable[str]) -> float:
    mask = np.ones(grid.shape, bool)
    for leg in legs:
        mask &= leg_mask(leg)
    return float(grid[mask].sum())


def price_combo(legs: list[dict], matches: dict[str, dict], ask: float | None = None) -> dict:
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
    model = anchored = apart = low = 1.0
    for key, names in by_match.items():
        m = matches[key]
        if m.get("error"):
            raise ComboError(f"{key}: {m['error']}")
        both = joint(m["anchored"], names)
        if both < 1e-9:
            raise ComboError(f"{key}: these legs cannot all happen")
        model *= joint(m["model"], names)
        anchored *= both
        shrunk, bids = both, {}
        for leg in names:
            if leg not in m["prices"]:
                raise ComboError(f"{key}: no price for {leg}")
            apart *= joint(m["anchored"], [leg])
            bid, top = _quote(leg, m["prices"][leg])
            shrunk *= bid / ((bid + top) / 2)
            bids[leg] = bid
        # Every leg only as likely as its bid: the lower of scaling the chance down and refitting.
        low *= min(shrunk, joint(tilt(m["anchored"], bids), names)) if min(bids.values()) > 0 else 0
    out = {"legs": legs, "same_match": any(len(v) > 1 for v in by_match.values()),
           "model": model, "anchored": anchored, "cautious": low, "legs_multiplied": apart,
           "lift": anchored / apart, "highest_price": highest_price(low)}
    if ask is None:
        return {**out, "verdict": "needs a quote"}
    if not 0 < ask < 1:
        raise ComboError(f"combo price must be between 0 and 1, got {ask}")
    cost = ask + fee(ask)
    verdict = ("worth a look" if low > cost else "too close to call" if anchored > cost
               else "only our model likes it" if model > cost else "overpriced")
    return {**out, "ask": ask, "cost": cost, "edge": anchored - cost, "cautious_edge": low - cost,
            "model_edge": model - cost, "verdict": verdict}


def prepare(slate: dict, now: datetime) -> dict[str, dict]:
    """Both grids per match. A match that cannot be used carries ``error`` instead."""
    out = {}
    for m in slate["matches"]:
        entry = {"prices": {k: q for k, q in m.get("prices", {}).items()
                            if q.get("bid") is not None and q.get("ask") is not None}}
        try:
            if m["id"] in out:
                raise ComboError("listed twice")
            if now >= _time(m["kickoff_utc"]):
                raise ComboError("already kicked off")
            if not entry["prices"]:
                raise ComboError("no leg prices")
            age = now - _time(m.get("priced_at_utc"))
            if not timedelta(0) <= age <= MAX_PRICE_AGE:
                raise ComboError(f"prices are {age.total_seconds() / 60:.0f} minutes old, "
                                 f"limit {MAX_PRICE_AGE.total_seconds() / 60:.0f}")
            entry["model"] = base_grid(m["goals"], m.get("p_1x2"))
            entry["anchored"] = tilt(entry["model"], market_targets(entry["prices"]))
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
    """Pairs of priced legs from one match that can both happen, neither implying the other. Pairs
    that pay on exactly the same scores are listed once."""
    out = []
    for key, m in matches.items():
        seen = set()
        if m.get("error"):
            continue
        for a, b in combinations(m["prices"], 2):
            x, y = leg_mask(a), leg_mask(b)
            same = (x & y).tobytes()
            if (x & y).any() and (x & ~y).any() and (y & ~x).any() and same not in seen:
                seen.add(same)
                out.append([{"match": key, "leg": a}, {"match": key, "leg": b}])
    return out


def build_report(slate: dict, now: datetime) -> dict:
    """Price the quoted combos, best cautious edge first, then list same-match pairs to look up."""
    matches = prepare(slate, now)
    quoted, abstained = [], []
    for c in slate.get("combos", []):
        try:
            if c.get("ask") is not None:
                age = now - _time(c.get("quoted_at_utc"))
                if not timedelta(0) <= age <= MAX_PRICE_AGE:
                    raise ComboError("the combo quote is too old")
            quoted.append(price_combo(c["legs"], matches, c.get("ask")))
        except ComboError as exc:
            abstained.append({"legs": c.get("legs"), "reason": str(exc)})
    quoted.sort(key=lambda r: r.get("cautious_edge", -math.inf), reverse=True)
    look_up = sorted((price_combo(legs, matches) for legs in same_match_pairs(matches)),
                     key=lambda r: r["lift"], reverse=True)
    return {
        "made_at_utc": now.isoformat(),
        "combos": quoted,
        "look_up": [r for r in look_up if r["highest_price"] > 0],
        "abstained": abstained,
        "skipped_matches": {k: m["error"] for k, m in matches.items() if m.get("error")},
    }


def check_report(slate: dict, report: dict, *, n: int = N_CHECK, seed: int = 1) -> list[str]:
    """Replay each priced combo by simulating scores instead of adding up the grid, and check the
    fee and verdict arithmetic again. Returns the problems found."""
    matches = prepare(slate, _time(report["made_at_utc"]))
    rng = np.random.default_rng(seed)
    draws = {}
    for key, m in matches.items():
        if not m.get("error"):
            cells = rng.choice(m["anchored"].size, n, p=m["anchored"].ravel())
            draws[key] = np.divmod(cells, MAX_GOALS + 1)
    problems = []
    for r in [*report["combos"], *report["look_up"]]:
        name = " + ".join(f"{x['match']} {x['leg']}" for x in r["legs"])
        if any(x["match"] not in draws for x in r["legs"]):
            problems.append(f"{name}: match has no usable prices")
            continue
        hit = np.ones(n, bool)
        for x in r["legs"]:
            home, away = draws[x["match"]]
            hit &= leg_mask(x["leg"])[home, away]
        p = r["anchored"]
        if abs(hit.mean() - p) > 5 * math.sqrt(max(p * (1 - p), 1e-6) / n):
            problems.append(f"{name}: simulated {hit.mean():.4f}, reported {p:.4f}")
        if "ask" in r:
            cost = r["ask"] + math.ceil(round(7 * r["ask"] * (1 - r["ask"]) * 100, 6)) / 1e4
            if abs(cost - r["cost"]) > 1e-9:
                problems.append(f"{name}: cost should be {cost:.4f}")
            if (r["verdict"] == "worth a look") != (r["cautious"] > cost):
                problems.append(f"{name}: verdict does not follow from the numbers")
    asks = [r.get("cautious_edge", -math.inf) for r in report["combos"]]
    if asks != sorted(asks, reverse=True):
        problems.append("combos are not in order")
    return problems
