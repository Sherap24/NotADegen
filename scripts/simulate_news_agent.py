"""How long the news agent trial needs (docs/news_agent.md). Every result here is invented.

Match chances are drawn around typical home, draw and away values. The agent moves each match by up
to the limit. The true chances are then either the unchanged ones or exactly the agent's.
"""

from __future__ import annotations

import numpy as np

from notadegen.evaluation.sequential import MIN_MATCHES, STEP
from notadegen.news_agent import CLAIM_RATIO, MAX_POINTS

REPEATS, MATCHES = 4000, 1000


def main() -> None:
    rng = np.random.default_rng(20261227)
    looks = np.arange(MIN_MATCHES, MATCHES + 1, STEP) - 1
    print("change | truth | mean gain | claimed ahead / behind by 200, 380, 1000 matches")
    for size in (2.0, 3.0, MAX_POINTS):
        for truth in ("unchanged", "agent"):
            q = np.clip(rng.dirichlet([4.4, 2.6, 3.0], (REPEATS, MATCHES)), 0.1, None)
            q /= q.sum(-1, keepdims=True)
            # Move `size` points from one random outcome to another.
            order = rng.permuted(np.tile([size, 0, -size], (REPEATS, MATCHES, 1)), axis=-1) / 100
            p = q + order
            true = p if truth == "agent" else q
            y = (rng.random((REPEATS, MATCHES, 1)) > true.cumsum(-1)[..., :2]).sum(-1)
            d = np.log(q) - np.log(p)
            got = np.take_along_axis(d, y[..., None], -1)[..., 0]
            total = -got.cumsum(-1)[:, looks]
            limit = np.log(CLAIM_RATIO)
            share = [f"{(total[:, looks < n] >= limit).any(1).mean():.1%} / "
                     f"{(total[:, looks < n] <= -limit).any(1).mean():.1%}"
                     for n in (200, 380, 1000)]
            print(f"{size:g} | {truth} | {-got.mean():+.4f} | "
                  + ", ".join(share))


if __name__ == "__main__":
    main()
