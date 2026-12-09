"""Paired comparison of a later model version against frozen Baseline v1 on a saved split.

Reads data/reports/predictions_<split>.csv (v1) and predictions_<split>_<version>.csv,
which come from `notadegen evaluate`. It does not refit any model. For every model family and
metric it reports the mean of the per-match difference new - v1 (negative means new has lower
loss) with a 95% interval from a week-block bootstrap. Both versions are scored on the same
fixtures.

    uv run python scripts/compare_versions.py validation [baseline_v2_1|baseline_v2]
"""

from __future__ import annotations

import sys

import pandas as pd

from notadegen.evaluation.metrics import _blocks, bootstrap, per_match_losses

METRICS = ["logloss_1x2", "rps_1x2", "logloss_total", "logloss_over_2_5", "logloss_btts",
           "logloss_exact_score"]


def compare(split: str, version: str = "baseline_v2_1", n_boot: int = 1000) -> pd.DataFrame:
    a = pd.read_csv(f"data/reports/predictions_{split}.csv", parse_dates=["kickoff_utc"])
    b = pd.read_csv(f"data/reports/predictions_{split}_{version}.csv",
                    parse_dates=["kickoff_utc"])
    rows = []
    for fam in sorted(set(a["model"]) & set(b["model"])):
        x = a[(a["model"] == fam) & ~a["abstained"]].set_index("fixture_id")
        y = b[(b["model"] == fam) & ~b["abstained"]].set_index("fixture_id")
        common = x.index.intersection(y.index).sort_values()
        x, y = x.loc[common], y.loc[common]
        lx, ly = per_match_losses(x), per_match_losses(y)
        blocks = _blocks(x["kickoff_utc"])
        row = {"model": fam, "n": len(common),
               "v1_abstained": int(a[(a["model"] == fam)]["abstained"].sum()),
               "v2_abstained": int(b[(b["model"] == fam)]["abstained"].sum())}
        for m in METRICS:
            d = (ly[m] - lx[m]).to_numpy()
            lo, hi = bootstrap(d, blocks, n_boot=n_boot)
            row[m] = f"{d.mean():+.4f} [{lo:+.4f}, {hi:+.4f}]"
        rows.append(row)
    return pd.DataFrame(rows)


if __name__ == "__main__":
    split = sys.argv[1]
    out = compare(split, sys.argv[2] if len(sys.argv) > 2 else "baseline_v2_1")
    print(out.to_string())
