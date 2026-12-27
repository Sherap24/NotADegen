"""News agent trial: small, sourced changes to Dixon-Coles v1, scored live (docs/news_agent.md).

An AI agent proposes; this code decides. The agent puts one file on the ``news-agent`` branch. The
public job checks it here and appends what passes to its own hash-chained file, ``news_agent.jsonl``
on the ``ledger`` branch, in the commit GitHub signs and dates. So the agent cannot change a model
forecast, exceed the limit, back-date an entry or replace one already recorded.

The names in capitals under "Registered" were fixed on 2026-12-27, before the first entry.
"""

from __future__ import annotations

import json
import math
import re
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
import pandas as pd

from notadegen.evaluation.metrics import outcome_index
from notadegen.evaluation.sequential import (
    AHEAD,
    BEHIND,
    EARLY,
    HORIZON,
    MIN_MATCHES,
    P_COLS,
    STEP,
    finished_in_order,
    possible_differences,
)
from notadegen.ledger import GENESIS, LedgerError, _canonical, _hash

NEWS_FILE = "news_agent.jsonl"
INBOX_FILE = "news_submission.json"  # the agent's proposal, read by the job and never published
KIND = "news_forecast"

# Registered 2026-12-27. A test fails if one changes. A new agent version starts a new comparison.
DECLARED = "2026-12-27"
VERSION = "news_agent_v1"
BASE = ("dixon_coles", "baseline_v1")
MAX_POINTS = 5.0  # most that home, draw or away may move, in percentage points
STEP_POINTS = 0.5
CLAIM_RATIO = 20.0  # 1 / 5%: how much likelier the results must be under one side to claim it

MIN_CHANCE = 0.02
MARGIN = timedelta(minutes=30)  # longer than for forecasts, so a nudge never holds one up
MAX_AGE = timedelta(hours=24)  # of the proposal, and of the moment a source was read
MAX_NEWS_AGE = timedelta(days=7)
MAX_TEXT, MAX_EVIDENCE, MAX_MATCHES, MAX_BYTES = 300, 8, 20, 200_000
STATUSES = ("confirmed", "reported")
# Prices would turn a test of news into a copy of the market. A short list, not a guarantee.
ODDS_SITES = re.compile(r"(^|[.-])(kalshi|polymarket|predictit|smarkets|betfair|bet365|paddypower|"
                        r"williamhill|ladbrokes|coral|draftkings|fanduel|pinnacle|unibet|betway|"
                        r"bwin|skybet|betmgm|oddschecker|oddsportal|oddspedia|the-odds-api|"
                        r"covers|actionnetwork)([.-]|$)")


def _time(value) -> datetime | None:
    try:
        at = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo else None


def _text(value) -> bool:
    return isinstance(value, str) and 0 < len(value.strip()) <= MAX_TEXT


# --- the agent's own record -----------------------------------------------------------------------
def read_record(path: Path) -> list[dict]:
    """Every entry, after checking the hash chain."""
    if not path.exists():
        return []
    out, prev = [], GENESIS
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
        r = json.loads(line)
        body = {k: v for k, v in r.items() if k != "record_hash"}
        if r.get("seq") != i or r.get("prev_hash") != prev or _hash(prev, body) != r["record_hash"]:
            raise LedgerError(f"news agent record: line {i + 1} was changed or is out of order")
        prev = r["record_hash"]
        out.append(r)
    return out


def due(forecasts: list[dict], held: list[dict], now: datetime) -> list[dict]:
    """T-24h Dixon-Coles forecasts of matches still to come that have no entry yet."""
    done = {r["base_hash"] for r in held}
    return [r for r in forecasts
            if r["kind"] == "forecast" and not r["abstained"] and r["horizon"] == HORIZON
            and (r["model"], r["model_version"]) == BASE and r["record_hash"] not in done
            and datetime.fromisoformat(r["kickoff_utc"]) > now + MARGIN]


# --- checking a proposal --------------------------------------------------------------------------
def _evidence_problems(e, made: datetime) -> list[str]:
    if not isinstance(e, dict):
        return ["evidence must be an object"]
    out = []
    if e.get("status") not in STATUSES:
        out.append(f"evidence status must be one of {', '.join(STATUSES)}")
    if not _text(e.get("claim")) or not _text(e.get("team")):
        out.append(f"evidence needs a team and a claim of at most {MAX_TEXT} characters")
    url = e.get("url")
    if not isinstance(url, str) or len(url) > 500 \
            or not re.fullmatch(r"https://[^\s\"'<>|()\[\]`]+", url):
        out.append("evidence needs a plain https link")
    else:
        try:
            host = urlsplit(url).hostname or ""
        except ValueError:
            host = ""
        if "." not in host or ODDS_SITES.search(host):
            out.append(f"{host or 'this link'} is not an allowed source")
    read = _time(e.get("read_at_utc"))
    if read is None or not made - MAX_AGE <= read <= made:
        out.append("read_at_utc must be within the 24 hours before made_at_utc")
    if (published := e.get("published_date")) is not None:  # null when the page shows none
        day = _time(f"{published}T00:00:00+00:00")
        if day is None or not made - MAX_NEWS_AGE - timedelta(days=1) <= day <= made:
            out.append("published_date must be null or a date in the past 7 days")
    return out


def nudged(base: dict, points: list[float]) -> list[float]:
    return [round(base["markets"][k] + x / 100, 12) for k, x in zip(P_COLS, points, strict=True)]


def _match_problems(m: dict, base: dict, made: datetime) -> list[str]:
    out = []
    if (m.get("home"), m.get("away")) != (base["home"], base["away"]):
        out.append("the clubs do not match the forecast named by base_hash")
    if made < datetime.fromisoformat(base["recorded_at_utc"]):
        out.append("made before the forecast it changes")
    points = m.get("points")
    if not isinstance(points, list) or len(points) != 3 \
            or any(type(x) not in (int, float) or not math.isfinite(x) for x in points):
        return [*out, "points must be three numbers: home, draw, away"]
    if any(abs(x) > MAX_POINTS for x in points):
        out.append(f"no chance may move more than {MAX_POINTS:g} points")
    if any(x % STEP_POINTS for x in points) or sum(points) != 0:
        out.append(f"points must be steps of {STEP_POINTS:g} that add up to zero")
    if min(nudged(base, points)) < MIN_CHANCE:
        out.append(f"no chance may fall below {MIN_CHANCE:.0%}")
    if not _text(m.get("why")):
        out.append(f"why is needed, in at most {MAX_TEXT} characters")
    evidence = m.get("evidence")
    if not isinstance(evidence, list) or len(evidence) > MAX_EVIDENCE:
        return [*out, f"evidence must be a list of at most {MAX_EVIDENCE}"]
    if any(points) and not evidence:
        out.append("a change needs at least one source")
    return out + [p for e in evidence for p in _evidence_problems(e, made)]


def check(doc, open_matches: list[dict], now: datetime) -> tuple[list[tuple[dict, dict]],
                                                                 list[str]]:
    """(accepted (match, base forecast) pairs, problems). A bad match never blocks a good one."""
    if not isinstance(doc, dict):
        return [], ["the file must hold one JSON object"]
    made = _time(doc.get("made_at_utc"))
    if doc.get("version") != VERSION:
        return [], [f"version must be {VERSION}"]
    if made is None or not now - MAX_AGE <= made <= now:
        return [], ["made_at_utc must be within the last 24 hours"]
    if not _text(doc.get("ai_model")):
        return [], ["ai_model is needed"]
    matches = doc.get("matches")
    if not isinstance(matches, list) or not 0 < len(matches) <= MAX_MATCHES:
        return [], [f"matches must be a list of 1 to {MAX_MATCHES}"]
    bases = {r["record_hash"]: r for r in open_matches}
    good, bad = [], []
    for i, m in enumerate(matches):
        base = bases.pop(m["base_hash"], None) if isinstance(m, dict) \
            and isinstance(m.get("base_hash"), str) else None
        found = ["not an open match, or listed twice"] if base is None \
            else _match_problems(m, base, made)
        if found:
            label = f"{base['home']} v {base['away']}" if base else f"match {i + 1}"
            bad += [f"{label}: {p}" for p in found]
        else:
            good.append((m, base))
    return good, bad


def record(path: Path, inbox: Path, forecasts: list[dict], now: datetime) -> str:
    """Append what passes. The first accepted entry for a match is final."""
    if not inbox.exists():
        return "no proposal"
    if inbox.stat().st_size > MAX_BYTES:
        raise ValueError("the proposal file is too large")
    held = read_record(path)
    doc = json.loads(inbox.read_text(encoding="utf-8"))
    # The same file is read on every run until the agent replaces it, so drop what is settled.
    still_open = due(forecasts, held, now)
    if isinstance(doc, dict) and isinstance(doc.get("matches"), list):
        settled = {r["record_hash"] for r in forecasts} - {r["record_hash"] for r in still_open}
        doc["matches"] = [m for m in doc["matches"] if not (
            isinstance(m, dict) and isinstance(m.get("base_hash"), str)
            and m["base_hash"] in settled)]
        if not doc["matches"]:
            return "nothing new"
    good, bad = check(doc, still_open, now)
    prev = held[-1]["record_hash"] if held else GENESIS
    lines = []
    for m, base in good:
        body = {
            "kind": KIND, "seq": len(held) + len(lines), "prev_hash": prev,
            "recorded_at_utc": now.isoformat(), "made_at_utc": doc["made_at_utc"],
            "version": VERSION, "ai_model": doc["ai_model"], "base_hash": base["record_hash"],
            "fixture_id": base["fixture_id"], "home": base["home"], "away": base["away"],
            "kickoff_utc": base["kickoff_utc"], "horizon": base["horizon"],
            "model": "news_agent", "points": [float(x) for x in m["points"]],
            "base": [base["markets"][k] for k in P_COLS], "p": nudged(base, m["points"]),
            "why": m["why"], "evidence": [
                {k: e.get(k) for k in ("team", "claim", "status", "url", "published_date",
                                       "read_at_utc")} for e in m["evidence"]]}
        prev = _hash(prev, body)
        lines.append(_canonical({**body, "record_hash": prev}) + "\n")
    if lines:
        with path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write("".join(lines))
    return "; ".join([f"recorded {len(lines)}", *(f"refused {p}" for p in bad)])


# --- scoring --------------------------------------------------------------------------------------
def pairs(held: list[dict], forecasts: list[dict]) -> pd.DataFrame:
    """The agent's and Dixon-Coles' chances for each entry, in kickoff order. Entries that change
    nothing count too: deciding that the news does not matter is a forecast."""
    bases = {r["record_hash"]: r for r in forecasts}
    rows = []
    for r in held:
        base = bases.get(r["base_hash"])
        if base is None or r["version"] != VERSION or r["recorded_at_utc"] >= r["kickoff_utc"]:
            continue
        rows.append({"fixture_id": r["fixture_id"], "kickoff_utc": pd.Timestamp(r["kickoff_utc"]),
                     **dict(zip(P_COLS, r["p"], strict=True)),
                     **{f"{k}_ref": base["markets"][k] for k in P_COLS}})
    cols = ["fixture_id", "kickoff_utc", *P_COLS, *(f"{k}_ref" for k in P_COLS)]
    return pd.DataFrame(rows, columns=cols).sort_values(["kickoff_utc", "fixture_id"],
                                                        ignore_index=True)


def coverage(held: list[dict], forecasts: list[dict], now: datetime) -> dict:
    """How many matches the agent could have covered since its first entry, and how many it did."""
    if not held:
        return {"possible": 0, "entered": 0, "changed": 0}
    first = min(r["kickoff_utc"] for r in held)
    could = [r["record_hash"] for r in forecasts
             if r["kind"] == "forecast" and not r["abstained"] and r["horizon"] == HORIZON
             and (r["model"], r["model_version"]) == BASE and r["kickoff_utc"] >= first
             and datetime.fromisoformat(r["kickoff_utc"]) <= now]
    mine = {r["base_hash"]: r for r in held}
    entered = [mine[h] for h in could if h in mine]
    return {"possible": len(could), "entered": len(entered),
            "changed": sum(any(r["points"]) for r in entered)}


def summary(path: Path, ledger, fixtures: pd.DataFrame, now: datetime) -> dict | None:
    """What is published. ``ledger`` is the temporary copy that holds the results."""
    held = read_record(path)
    if not held:
        return None
    forecasts = [r for r in ledger.records() if r["kind"] == "forecast"]
    both = pairs(held, forecasts)
    done = both if both.empty else finished_in_order(both, ledger.outcomes(), fixtures,
                                                     pd.Timestamp(now))
    return {"declared": DECLARED, "version": VERSION, "max_points": MAX_POINTS,
            "claim_ratio": CLAIM_RATIO, "min_matches": MIN_MATCHES, "step": STEP,
            "coverage": coverage(held, forecasts, now), **score(done)}


def score(done: pd.DataFrame) -> dict:
    """How much likelier the results are under the agent's chances than under Dixon-Coles'. If
    Dixon-Coles were exactly right, this ratio would ever reach 20 at most 5% of the time, however
    often anyone looks (Ville's inequality), and the same holds the other way round."""
    n = len(done) // STEP * STEP
    out = {"matches": len(done), "matches_used": 0, "verdict": EARLY}
    if n < MIN_MATCHES:
        return out
    done = done.iloc[:n]
    d = possible_differences(done[list(P_COLS)], done[[f"{k}_ref" for k in P_COLS]])
    y = outcome_index(done["fthg"].to_numpy(), done["ftag"].to_numpy())
    total = float(d[np.arange(n), y].sum())  # log loss of the agent minus that of Dixon-Coles
    ratio = math.exp(-total)
    return {**out, "matches_used": n, "log_loss_difference": round(total / n, 4),
            "ratio": float(f"{ratio:.2g}"),
            "verdict": AHEAD if ratio >= CLAIM_RATIO else
            BEHIND if ratio <= 1 / CLAIM_RATIO else EARLY}


def readme_lines(s: dict | None) -> list[str]:
    """README section. The agent's own words stay in the data file: they are not our text."""
    if not s:
        return []
    c = s["coverage"]
    if "ratio" in s:
        found = (f"Over {s['matches_used']} matches the results are {s['ratio']:g} times as likely "
                 f"under the agent's chances as under Dixon-Coles': **{s['verdict']}**. A claim "
                 f"needs {s['claim_ratio']:g} times, or one {s['claim_ratio']:g}th.")
    else:
        found = f"The verdict is shown from {s['min_matches']} finished matches."
    return ["", "## News agent trial", "",
            "An AI agent reads team news and may move Dixon-Coles v1's home, draw and away chances "
            f"by at most {s['max_points']:g} points each, with sources. It is scored against the "
            "unchanged forecast on the same matches. "
            f"So far it entered {c['entered']} of {c['possible']} possible matches that have "
            f"kicked off and changed {c['changed']} of them. {found}", "",
            "Every entry and its sources are in `news_agent.jsonl`. The texts there are the AI's. "
            "Method: `docs/news_agent.md` on the main branch."]
