"""Render evaluation JSON reports as the markdown tables used in docs/evaluation.md.

Usage: uv run python scripts/eval_markdown.py [--reports data/reports]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

SPLITS = ("dev", "validation", "test", "holdout_2026")
ORDER = ("naive", "poisson", "dixon_coles", "elo")
METRICS = (("logloss_1x2", "1X2 log loss"), ("brier_1x2", "1X2 Brier"), ("rps_1x2", "1X2 RPS"),
           ("logloss_exact_score", "Exact-score log loss"),
           ("logloss_home_goals", "Home-goals log loss"),
           ("logloss_away_goals", "Away-goals log loss"),
           ("logloss_total", "Total-goals log loss"), ("brier_over_2_5", "Over 2.5 Brier"),
           ("logloss_btts", "BTTS log loss"))


def fmt(v: dict) -> str:
    out = f"{v['mean']:.4f}"
    d = v.get("diff_vs_naive")
    if d:
        lo, hi = d["ci95"]
        mark = "" if lo <= 0 <= hi else " *"
        out += f" ({d['mean']:+.4f} [{lo:+.4f}, {hi:+.4f}]{mark})"
    return out


def cal(c: dict) -> str:
    slope = "n/a" if c.get("slope") is None else f"{c['slope']:.2f}"
    return f"{c['ece']:.3f} ({slope})"


def pairwise(r: dict, models: list[str]) -> list[str]:
    rows = []
    for m in models:
        for other, d in r["models"][m].get("pairwise_logloss_1x2", {}).items():
            lo, hi = d["ci95"]
            rows.append(f"| {m} {other.replace('minus_', 'minus ')} | {d['mean']:+.4f} | "
                        f"[{lo:+.4f}, {hi:+.4f}] |")
    if not rows:
        return []
    return ["", "Paired 1X2 log-loss differences between team models (week-block bootstrap):",
            "", "| Pair | Mean | 95% CI |", "| --- | --- | --- |", *rows]


def render(r: dict) -> str:
    models = [m for m in ORDER if m in r["models"]]
    lines = [f"**{r['split']}**: {r['n_fixtures']} fixtures, seasons "
             f"{r['seasons'][0]} to {r['seasons'][-1]}; config `{r['config_hash']}`; "
             f"test-set status: {r.get('test_set_status', 'n/a')}.", "",
             "| Metric | " + " | ".join(models) + " |",
             "| --- | " + " | ".join("---" for _ in models) + " |"]
    for key, label in METRICS:
        lines.append(f"| {label} | " + " | ".join(fmt(r["models"][m][key]) for m in models)
                     + " |")
    for mk, label in (("p_home", "ECE home"), ("p_draw", "ECE draw"),
                      ("p_over_2_5", "ECE over 2.5"), ("p_btts", "ECE BTTS")):
        lines.append(f"| {label} (slope) | " + " | ".join(
            cal(r["models"][m]["calibration"][mk]) for m in models) + " |")
    lines += pairwise(r, models)
    o = r["observed"]
    lines += ["", f"Observed: home {o['home']:.1%}, draw {o['draw']:.1%}, away {o['away']:.1%}, "
              f"over 2.5 {o['over_2_5']:.1%}, BTTS {o['btts']:.1%}, "
              f"{o['mean_goals']:.2f} goals per match.", ""]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reports", default="data/reports")
    args = ap.parse_args()
    for s in SPLITS:
        p = Path(args.reports) / f"eval_{s}.json"
        if p.exists():
            print(render(json.loads(p.read_text(encoding="utf-8"))))


if __name__ == "__main__":
    main()
