"""Paper trades on recorded Kalshi prices, scored against the closing price. No orders, no stakes.

The rules below were fixed on 2026-12-25, before any price was recorded. Do not change them once
recording has started: a new rule needs a new ``RULES`` name and only later matches.

Fair price: remove the margin from each sharp bookmaker's prices (power method), then average them.
Kalshi's own price is left out of the average.

Two kinds of paper trade, at most one result per match each:

* ``taker``: buy at Kalshi's listed price when fair value beats price plus fee by ``MARGIN``. The
  first window with such a gap counts, and the largest gap in it.
* ``maker``: a day before kickoff, bid ``MARGIN`` below fair value on each outcome and leave
  the bid. It counts as filled only if a later snapshot lists a price at or below the bid. Fills between
  snapshots are missed. Several fills in one match are averaged.

Score: fair closing price divided by what was paid including the fee, minus 1. The verdict on each
kind uses its first ``N_VERDICT`` scored matches and is read once.
"""

from __future__ import annotations

import math
from datetime import timedelta

import numpy as np
from scipy.optimize import brentq

from notadegen.evaluation.metrics import bootstrap
from notadegen.prices import SHARP_BOOKS, VENUE, WINDOWS, parse_time, window_of

RULES = "paper_v1"
TAKER_FEE = 0.07   # Kalshi fee schedule of 7 July 2026: rate * price * (1 - price) per contract
MAKER_FEE = 0.0175
MARGIN = 0.01
MIN_SHARP_BOOKS = 2
MAX_PRICE_AGE = timedelta(minutes=30)
N_VERDICT = 150
MIN_WEEKS = 8
KINDS = ("taker", "maker")
ENTRY_WINDOWS = [w for w in WINDOWS if w != "close"]


def remove_margin(odds: list[float]) -> np.ndarray:
    """Probabilities that sum to 1, from decimal odds (power method)."""
    q = 1.0 / np.asarray(odds, float)
    k = brentq(lambda k: float((q ** k).sum() - 1), 0.2, 5.0)
    p = q ** k
    return p / p.sum()


def _fresh(match: dict, book: str, retrieved) -> list[float] | None:
    row = match["books"].get(book, {})
    if "back" not in row or not row.get("updated"):
        return None
    return row["back"] if retrieved - parse_time(row["updated"]) <= MAX_PRICE_AGE else None


def fair_price(match: dict, retrieved) -> np.ndarray | None:
    """Average margin-free probability of the sharp bookmakers, or None if too few are fresh."""
    quotes = [q for b in SHARP_BOOKS if (q := _fresh(match, b, retrieved))]
    if len(quotes) < MIN_SHARP_BOOKS:
        return None
    return np.mean([remove_margin(q) for q in quotes], axis=0)


def with_fee(price: np.ndarray, rate: float) -> np.ndarray:
    return price + rate * price * (1 - price)


def by_match(snapshots: list[dict]) -> dict[str, dict]:
    """Per match, the first snapshot in each window. If the kickoff moved, only the last known
    kickoff counts."""
    seen: dict[str, list] = {}
    for s in sorted(snapshots, key=lambda s: s["retrieved"]):
        retrieved = parse_time(s["retrieved"])
        for m in s["matches"]:
            seen.setdefault(m["id"], []).append((retrieved, m))
    out = {}
    for match_id, rows in seen.items():
        kickoff = parse_time(rows[-1][1]["kickoff"])
        windows: dict[str, dict] = {}
        for retrieved, m in rows:
            name = window_of(kickoff - retrieved)
            if name is None or name in windows or parse_time(m["kickoff"]) != kickoff:
                continue
            venue = _fresh(m, VENUE, retrieved)
            windows[name] = {"fair": fair_price(m, retrieved),
                             "ask": None if venue is None else 1 / np.asarray(venue)}
        out[match_id] = {"kickoff": kickoff, "windows": windows}
    return out


def taker_entry(windows: dict[str, dict]) -> tuple[int, float] | None:
    """(outcome, amount paid) of the paper purchase, if any."""
    for name in ENTRY_WINDOWS:
        w = windows.get(name)
        if w is None or w["fair"] is None or w["ask"] is None:
            continue
        paid = with_fee(w["ask"], TAKER_FEE)
        gap = w["fair"] - paid
        best = int(gap.argmax())
        if gap[best] >= MARGIN:
            return best, float(paid[best])
    return None


def maker_fills(windows: dict[str, dict]) -> list[tuple[int, float]]:
    """(outcome, amount paid) of every bid left a day ahead that a later price reached."""
    day = windows.get("day")
    if day is None or day["fair"] is None or day["ask"] is None:
        return []
    fills = []
    for k in range(3):
        bid = math.floor((day["fair"][k] - MARGIN) * 100 + 1e-9) / 100  # whole cents
        if bid <= 0 or bid >= day["ask"][k]:  # it would trade at once, so it is not a resting bid
            continue
        later = [windows[n]["ask"][k] for n in WINDOWS
                 if n != "day" and n in windows and windows[n]["ask"] is not None]
        if any(a <= bid + 1e-9 for a in later):
            fills.append((k, float(with_fee(np.float64(bid), MAKER_FEE))))
    return fills


def paper_trades(snapshots: list[dict]) -> list[dict]:
    """One row per match and kind. ``value`` is None when the match has no usable close."""
    rows = []
    for match_id, m in by_match(snapshots).items():
        close = m["windows"].get("close", {}).get("fair")
        taker = taker_entry(m["windows"])
        for kind, entries in (("taker", [taker] if taker else []),
                              ("maker", maker_fills(m["windows"]))):
            if entries:
                value = None if close is None else float(
                    np.mean([close[k] / paid - 1 for k, paid in entries]))
                rows.append({"match_id": match_id, "kickoff": m["kickoff"], "kind": kind,
                             "value": value})
    return sorted(rows, key=lambda r: (r["kickoff"], r["match_id"], r["kind"]))


def summarize(snapshots: list[dict], now) -> dict:
    """Averages only, never prices. Matches that have not kicked off yet are left out."""
    done = {i: m for i, m in by_match(snapshots).items() if m["kickoff"] <= now}
    trades = [t for t in paper_trades(snapshots) if t["match_id"] in done]
    windows = [m["windows"] for m in done.values()]
    out = {"rules": RULES, "matches": len(done),
           "windows": {n: sum(n in w for w in windows) for n in WINDOWS},
           "with_kalshi": {n: sum(n in w and w[n]["ask"] is not None for w in windows)
                           for n in WINDOWS},
           "with_fair_price": {n: sum(n in w and w[n]["fair"] is not None for w in windows)
                               for n in WINDOWS},
           "kinds": {}}
    for kind in KINDS:
        mine = [t for t in trades if t["kind"] == kind]
        scored = [t for t in mine if t["value"] is not None][:N_VERDICT]
        r = {"trades": len(mine), "no_close": sum(t["value"] is None for t in mine),
             "scored": len(scored), "verdict": "too early"}
        if len(scored) == N_VERDICT:
            iso = [t["kickoff"].isocalendar() for t in scored]
            weeks = np.array([i.year * 100 + i.week for i in iso])
            values = np.array([t["value"] for t in scored])
            r["mean"] = float(values.mean())
            if len(np.unique(weeks)) < MIN_WEEKS:
                r["verdict"] = "too few weeks to judge"
            else:
                lo, hi = bootstrap(values, weeks, n_boot=5000)
                r["range"] = [float(lo), float(hi)]
                r["verdict"] = "continue" if lo > 0 else "drop"
        out["kinds"][kind] = r
    return out


def report_lines(summary: dict) -> list[str]:
    lines = [f"Rules {summary['rules']}. Matches kicked off since recording began: "
             f"{summary['matches']}"]
    for n in WINDOWS:
        lines.append(f"  {n:12s} recorded {summary['windows'][n]}, with Kalshi "
                     f"{summary['with_kalshi'][n]}, with a fair price "
                     f"{summary['with_fair_price'][n]}")
    for kind, r in summary["kinds"].items():
        lines.append(f"{kind}: {r['trades']} paper trades, {r['no_close']} without a close, "
                     f"{r['scored']} of {N_VERDICT} scored: {r['verdict']}")
        if "mean" in r:
            span = "" if "range" not in r else (f" (95% range {r['range'][0]:+.1%} to "
                                                f"{r['range'][1]:+.1%})")
            lines.append(f"  average value against the close {r['mean']:+.1%}{span}")
    lines.append("Paper only. Beating the close does not prove that real orders would have filled.")
    return lines
