"""What people can read back from the public ledger: the reasons behind a forecast, the matches that
have been played, and one table of everything (docs/public_ledger.md).

Everything here comes from forecasts already in the ledger. Nothing is forecast again.
"""

from __future__ import annotations

import csv
import io

import pandas as pd

from notadegen.prospective import Inputs

# football-data.org's terms don't clearly say whether scores may be republished, and the owner
# chose on 2026-12-25 not to show them. While this is False, no score reaches a public file.
SHOW_RESULTS = False
NOT_ON = ("postponed", "cancelled", "suspended")
OUTCOMES = ("p_home", "p_draw", "p_away")
# The models named on the site. The league average and the trials are left to the full table.
SHOWN_MODELS = ("dixon_coles", "poisson", "elo")
COLUMNS = ("kickoff_utc", "home", "away", "model", "model_version", "window", "recorded_at_utc",
           *OUTCOMES, "expected_home_goals", "expected_away_goals", "p_over_2_5", "p_btts",
           "record_hash")
RESULT_COLUMNS = ("final_home_goals", "final_away_goals")


def _made(records: list[dict]) -> list[dict]:
    return [r for r in records if r["kind"] == "forecast" and not r["abstained"]]


def _p(r: dict) -> list[float]:
    return [round(r["markets"][k], 4) for k in OUTCOMES]


def describe(history: list[dict], reference: tuple[str, str]) -> dict:
    """One match as the site shows it, from all its forecasts in the order they were recorded."""
    ours = [r for r in history if (r["model"], r["model_version"]) == reference]
    last = ours[-1]
    grid = last["score_matrix"]
    # The last row and column hold "this many or more", so they aren't scores
    scores = sorted(((p, h, a) for h, row in enumerate(grid[:-1]) for a, p in enumerate(row[:-1])),
                    key=lambda s: (-s[0], s[1], s[2]))[:3]
    models = {r["model"]: _p(r) for r in history
              if r["model_version"] == reference[1] and r["model"] in SHOWN_MODELS}
    out = {"kickoff_utc": last["kickoff_utc"], "home": last["home"], "away": last["away"],
           "p": _p(last), "recorded_at_utc": last["recorded_at_utc"],
           "goals": [round(last["markets"][k], 2) for k in ("exp_home", "exp_away")],
           "scores": [[h, a, round(p, 4)] for p, h, a in scores], "models": models}
    if len(ours) > 1:
        out["first"] = {"p": _p(ours[0]), "recorded_at_utc": ours[0]["recorded_at_utc"]}
    return out


def past_matches(records: list[dict], inputs: Inputs, reference: tuple[str, str], *,
                 show_results: bool = SHOW_RESULTS) -> list[dict]:
    """Every match forecast and since kicked off, newest first, right or wrong."""
    now = pd.Timestamp(inputs.as_of)
    fixtures = inputs.frame.set_index("fixture_id")
    by_match: dict[str, list[dict]] = {}
    for r in _made(records):
        by_match.setdefault(r["fixture_id"], []).append(r)
    out = []
    for fixture_id, history in by_match.items():
        if fixture_id not in fixtures.index:
            continue
        row = fixtures.loc[fixture_id]
        # As in the scores, a forecast made for a kickoff that later moved is void
        history = [r for r in history if pd.Timestamp(r["kickoff_utc"]) == row["kickoff_utc"]]
        if not row["kickoff_utc"] <= now or not any(
                (r["model"], r["model_version"]) == reference for r in history):
            continue
        match = describe(history, reference)
        if row["status"] in NOT_ON:
            match["off"] = True
        elif show_results and _settled(row, now):
            match["result"] = [int(row["fthg"]), int(row["ftag"])]
        out.append(match)
    return sorted(out, key=lambda m: (m["kickoff_utc"], m["home"]), reverse=True)


def _settled(row: pd.Series, now: pd.Timestamp) -> bool:
    return (pd.notna(row["fthg"]) and pd.notna(row["result_available_utc"])
            and row["result_available_utc"] <= now)


def forecast_table(records: list[dict], inputs: Inputs, *,
                   show_results: bool = SHOW_RESULTS) -> str:
    """Every forecast by every model as CSV, in ledger order, with the time it was recorded."""
    now = pd.Timestamp(inputs.as_of)
    settled = {r.fixture_id: (int(r.fthg), int(r.ftag))
               for _, r in inputs.frame.iterrows() if _settled(r, now)} if show_results else {}
    text = io.StringIO()
    table = csv.writer(text, lineterminator="\n")
    table.writerow(COLUMNS + (RESULT_COLUMNS if show_results else ()))
    for r in _made(records):
        m = r["markets"]
        row = [r["kickoff_utc"], r["home"], r["away"], r["model"], r["model_version"],
               r["horizon"], r["recorded_at_utc"], *_p(r), round(m["exp_home"], 3),
               round(m["exp_away"], 3), round(m["p_over_2_5"], 4), round(m["p_btts"], 4),
               r["record_hash"]]
        table.writerow(row + (list(settled.get(r["fixture_id"], ("", ""))) if show_results else []))
    return text.getvalue()
