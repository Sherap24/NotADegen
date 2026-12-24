"""The front page game (site/game.js) must use the same Brier score as the project."""

from __future__ import annotations

import itertools
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from notadegen.evaluation.metrics import per_match_losses
from notadegen.evaluation.walkforward import TEAM_BINS, TOTAL_BINS

GAME = Path(__file__).resolve().parents[1] / "site" / "game.js"
SCORES = [(1, 0), (0, 0), (0, 1)]  # home win, draw, away win

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")


def run(expression: str):
    code = f"const G = require({json.dumps(str(GAME))}); console.log(JSON.stringify({expression}))"
    return json.loads(subprocess.run(["node", "-e", code], check=True, capture_output=True,
                                     text=True).stdout)


def points(p, y) -> int:
    return run(f"G.points({json.dumps(p)}, {y})")


def test_points_match_the_project_brier_score():
    pd = pytest.importorskip("pandas")
    splits = [[40, 25, 35], [16.0, 25.0, 59.1], [0, 0, 100], [33, 34, 33]]
    rows = []
    for p, (h, a) in itertools.product(splits, SCORES):
        q = np.array(p) / sum(p)
        rows.append({"fthg": h, "ftag": a, "p_home": q[0], "p_draw": q[1], "p_away": q[2],
                     "p_over_2_5": 0.5, "p_btts": 0.5, "p_score_actual": 0.1,
                     **{f"p_total_{k}": 0.1 for k in range(TOTAL_BINS)},
                     **{f"p_{s}_{k}": 0.1 for s in ("hg", "ag") for k in range(TEAM_BINS)}})
    brier = per_match_losses(pd.DataFrame(rows))["brier_1x2"]
    got = run(f"{json.dumps(splits)}.flatMap(p => [0, 1, 2].map(y => G.points(p, y)))")
    assert np.abs(np.array(got) - 100 * (1 - brier / 2)).max() <= 0.5 + 1e-9


def test_the_values_the_page_quotes():
    assert points([1, 1, 1], 0) == 67
    assert points([33, 34, 33], 2) == 66  # the bar’s starting split: the page says "about 67"
    assert points([100, 0, 0], 0) == 100
    assert points([100, 0, 0], 2) == 0


def test_honest_percentages_do_best_on_average():
    truth = [50, 30, 20]
    grid = [[h, d, 100 - h - d] for h in range(0, 101, 10) for d in range(0, 101 - h, 10)]
    got = run(f"{json.dumps(grid)}.map(p => {json.dumps(truth)}"
              ".reduce((t, q, y) => t + q * G.points(p, y), 0))")
    assert grid[int(np.argmax(got))] == truth


def test_luck_equals_listing_every_possible_set_of_results():
    yours = [[60, 20, 20], [10, 30, 60], [33, 34, 33], [80, 15, 5]]
    model = [[45, 27, 28], [35, 30, 35], [64.1, 23.1, 12.8], [50, 25, 25]]
    table = run(f"[{json.dumps(yours)}, {json.dumps(model)}]"
                ".map(s => s.map(p => [0, 1, 2].map(y => G.points(p, y))))")
    chance = 0.0
    for ys in itertools.product(range(3), repeat=4):
        gap = sum(table[0][i][y] - table[1][i][y] for i, y in enumerate(ys))
        if gap > 0:
            chance += np.prod([model[i][y] / sum(model[i]) for i, y in enumerate(ys)])
    assert run(f"G.luck({json.dumps(yours)}, {json.dumps(model)})") == pytest.approx(chance)
    assert run(f"G.luck({json.dumps(model)}, {json.dumps(model)})") == 0
