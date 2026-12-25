"""Does the score grid know how legs of one match go together? (docs/combos.md)

Rules fixed before the first run:

* Frozen Dixon-Coles v1, forecasts 24 hours before kickoff, development seasons 2001/02 to 2022/23
  and, separately, validation 2023/24 to 2024/25. Nothing is tuned. 2025/26 and later are not used.
* Every pair from: home, draw, away; over 1.5, over 2.5, over 3.5, under 2.5; both teams to score
  yes and no, taking one leg from each of two groups. Pairs that cannot both happen, or where one
  leg implies the other, are left out.
* Main test: log loss of the pair read off the grid, against the product of the same grid's two
  single-leg chances. Both use the same single-leg forecasts, so the gap is the correlation alone.
  Averaged over pairs within a match. 95% intervals resample weeks.
"""

from __future__ import annotations

import argparse
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from notadegen.availability import RETRO_V1
from notadegen.combos import joint, leg_mask
from notadegen.evaluation.metrics import _blocks, bootstrap
from notadegen.evaluation.protocol import SPLITS, load_config
from notadegen.evaluation.walkforward import anchor_batches
from notadegen.matches import match_frame
from notadegen.models import build_model
from notadegen.store import DB_NAME, read_build

GROUPS = (("home", "draw", "away"), ("over_1.5", "over_2.5", "over_3.5", "under_2.5"),
          ("btts_yes", "btts_no"))


def pairs() -> list[tuple[str, str]]:
    out = []
    for i, one in enumerate(GROUPS):
        for two in GROUPS[i + 1:]:
            for a in one:
                for b in two:
                    x, y = leg_mask(a), leg_mask(b)
                    if (x & y).any() and (x & ~y).any() and (y & ~x).any():
                        out.append((a, b))
    return out


def log_loss(p, y):
    p = np.clip(p, 1e-12, 1 - 1e-12)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    args = ap.parse_args()
    df = match_frame(read_build(Path(args.data_dir) / DB_NAME)[0], RETRO_V1)
    cfg = next(c for c in load_config()["models"] if c["model"] == "dixon_coles")
    for split in ("dev", "validation"):
        rows = []
        for anchor, tgt, train, _ in anchor_batches(df, SPLITS[split],
                                                    horizon=timedelta(hours=24), policy=RETRO_V1):
            grids = build_model(cfg).fit(train, anchor).predict_matrix(
                tgt.drop(columns=["fthg", "ftag"]))
            for grid, m in zip(grids, tgt.itertuples(), strict=True):
                for a, b in pairs():
                    rows.append((m.fixture_id, m.kickoff_utc if pd.notna(m.kickoff_utc)
                                 else pd.Timestamp(m.kickoff_date_local, tz="UTC"), f"{a} + {b}",
                                 joint(grid, (a, b)), joint(grid, (a,)) * joint(grid, (b,)),
                                 bool(leg_mask(a)[int(m.fthg), int(m.ftag)]
                                      and leg_mask(b)[int(m.fthg), int(m.ftag)])))
        r = pd.DataFrame(rows, columns=["fixture", "kickoff", "pair", "grid", "product", "hit"])
        r["diff"] = log_loss(r["grid"], r["hit"]) - log_loss(r["product"], r["hit"])
        per = r.groupby("fixture").agg(diff=("diff", "mean"), kickoff=("kickoff", "first"))
        lo, hi = bootstrap(per["diff"].to_numpy(), _blocks(per["kickoff"]))
        print(f"\n{split}: {len(per)} matches, grid minus product {per['diff'].mean():+.4f} "
              f"[{lo:+.4f}, {hi:+.4f}]")
        t = r.groupby("pair").agg(grid=("grid", "mean"), product=("product", "mean"),
                                  happened=("hit", "mean"), diff=("diff", "mean"))
        print((100 * t[["grid", "product", "happened"]]).round(1).join(t["diff"].round(4))
              .to_string())


if __name__ == "__main__":
    main()
