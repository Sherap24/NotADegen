"""The words around each forecast on the live page (site/record.js)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "site" / "record.js"
MATCH = {"home": "Alpha", "away": "Bravo", "p": [0.5, 0.3, 0.2], "goals": [1.52, 0.94],
         "scores": [[1, 0, 0.14], [1, 1, 0.12], [2, 0, 0.1]],
         "models": {"dixon_coles": [0.5, 0.3, 0.2], "poisson": [0.52, 0.27, 0.21],
                    "elo": [0.44, 0.3, 0.26]},
         "first": {"p": [0.47, 0.3, 0.23], "recorded_at_utc": "2030-01-01T00:00:00+00:00"}}

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")


def run(expression: str):
    code = (f"const R = require({json.dumps(str(SCRIPT))}), pct = v => Math.round(v * 100) + '%', "
            f"m = {json.dumps(MATCH)}; console.log(JSON.stringify({expression}))")
    return json.loads(subprocess.run(["node", "-e", code], check=True, capture_output=True,
                                     text=True, encoding="utf-8").stdout)


def test_reasons_use_only_the_published_numbers():
    text = " ".join(run("R.why(m, n => n, pct)"))
    assert "1.5 goals for Alpha and 0.9 for Bravo" in text
    assert "1–0 (14%), 1–1 (12%), 2–0 (10%)" in text
    assert "3 models give Alpha to win between 44% and 52%" in text
    assert "home 47%, draw 30%, away 23%" in text


def test_a_file_without_reasons_shows_none():
    assert run("R.why({home: 'Alpha', away: 'Bravo', p: m.p}, n => n, pct)") == []


def test_wrong_forecasts_are_called_wrong():
    right, wrong, off, unknown = run(
        "[{...m, result: [2, 0]}, {...m, result: [0, 1]}, {...m, off: true}, m]"
        ".map(x => R.ending(x, pct))")
    assert right == {"score": "2–0", "text": "The likeliest result came up, at 50%."}
    assert wrong["score"] == "0–1" and "didn’t come up" in wrong["text"] and "20%" in wrong["text"]
    assert "Postponed" in off["text"] and unknown["text"] == ""


def test_tally_counts_only_known_results():
    assert run("R.tally([{...m, result: [1, 0]}, {...m, result: [1, 1]}, m,"
               " {...m, off: true}])") == {"known": 2, "right": 1}


def test_old_numbers_are_flagged():
    now = "Date.parse('2030-01-03T00:00:00Z')"
    assert run(f"['2030-01-01T11:00:00Z', '2030-01-01T13:00:00Z'].map(t => R.late(t, {now}))") \
        == [True, False]
