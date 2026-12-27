# /// script
# requires-python = ">=3.12"
# dependencies = ["mcp>=2.4,<3"]
# ///
"""Read-only MCP server over the public NotADegen forecast record (docs/mcp_server.md).

One file that needs only the MCP kit, so anyone can run it without installing the project:

    uv run https://raw.githubusercontent.com/Sherap24/NotADegen/main/mcp_server/server.py

It downloads the public files, checks the hash chain itself and answers from them. It has no key, no
write access and no way to make a forecast.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

REPO = "Sherap24/NotADegen"
RAW = "https://raw.githubusercontent.com/{repo}/{ref}/{name}"
FILES = ("forecasts.jsonl", "season.jsonl", "scoreboard.json", "coverage.json")
MAX_AGE_S = 300
MAX_BYTES = 60_000_000
MAX_ROWS = 50
GENESIS = "0" * 64
Window = Literal["T-72h", "T-24h", "T-3h"]
Model = Literal["dixon_coles", "poisson", "elo", "average", "naive"]
MISSING = [
    "match results and final scores, so nobody can work out from here how a model did on one "
    "match, one club or a group such as away favourites",
    "betting odds, prices or any comparison with bookmakers",
    "injuries, line-ups and player forecasts",
    "Champions League forecasts and matches from before 24 December 2026",
]
INSTRUCTIONS = f"""Answers questions about NotADegen's public Premier League forecasts, which were
recorded before kickoff.

- Use only what the tools return. Never fill a gap from memory or work out a probability yourself.
- Give the record_id of every forecast you quote.
- The record does not hold: {'; '.join(MISSING)}. If a question needs one of these, say it can't be
  answered from this record.
- Average scores are log loss: lower is better. Under 100 matches, say it is too early to judge.
- "naive" is the league-average baseline. "average" and "candidate_v3_draw" are trials.
- This is research, not betting advice."""


def record_hash(record: dict) -> str:
    """The hash rule of src/notadegen/ledger.py, repeated here so that this is a separate check."""
    body = {k: v for k, v in record.items() if k != "record_hash"}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256((record["prev_hash"] + text).encode()).hexdigest()


def check_chain(records: list[dict]) -> None:
    prev = GENESIS
    for i, r in enumerate(records):
        if r.get("seq") != i or r.get("prev_hash") != prev or record_hash(r) != r["record_hash"]:
            raise ToolError(f"The hash chain breaks at record {i}, so the record can't be trusted. "
                            "Do not answer from it.")
        prev = r["record_hash"]


class Record:
    """The published files, downloaded again when older than five minutes."""

    def __init__(self, ref: str = "ledger", fetch: Callable[[str], bytes] | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.ref, self.clock = ref, clock
        self.fetch = fetch or self._download
        self._at: float | None = None
        self._files: dict[str, Any] = {}

    def _download(self, name: str) -> bytes:
        url = RAW.format(repo=REPO, ref=self.ref, name=name)
        with urllib.request.urlopen(url, timeout=30) as resp:  # noqa: S310 - fixed host
            body = resp.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ToolError(f"{name} is larger than this server accepts.")
        return body

    def load(self) -> dict[str, Any]:
        if self._at is None or self.clock() - self._at > MAX_AGE_S:
            try:
                raw = {name: self.fetch(name).decode() for name in FILES}
            except (urllib.error.URLError, TimeoutError) as exc:
                raise ToolError(f"The public record can't be downloaded now ({exc}).") from exc
            files = {n: [json.loads(line) for line in t.splitlines() if line.strip()]
                     if n.endswith("l") else json.loads(t) for n, t in raw.items()}
            check_chain(files["forecasts.jsonl"])
            self._files, self._at = files, self.clock()
        return self._files

    @property
    def forecasts(self) -> list[dict]:
        return self.load()["forecasts.jsonl"]


def _plain(name: str) -> str:
    return re.sub(r"[^a-z ]", "", name.lower().replace("&", "and")).strip()


SHORT = {"man city": "manchester city", "man utd": "manchester united", "spurs": "tottenham",
         "man united": "manchester united", "wolves": "wolverhampton"}


def find_club(name: str, clubs: set[str]) -> str:
    wanted = SHORT.get(_plain(name), _plain(name))
    found = [c for c in sorted(clubs) if wanted and wanted in _plain(c)]
    if len(found) == 1:
        return found[0]
    problem = "matches more than one club" if found else "is not in the record"
    raise ToolError(f"{name!r} {problem}. Clubs: {', '.join(found or sorted(clubs))}.")


def _day(value: str, field: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ToolError(f"{field} must be a date such as 2026-12-29.") from None


def _summary(r: dict) -> dict:
    m = r["markets"] if not r["abstained"] else None
    return {
        "record_id": r["record_hash"][:16], "home": r["home"], "away": r["away"],
        "kickoff_utc": r["kickoff_utc"], "model": r["model"], "model_version": r["model_version"],
        "window": r["horizon"], "recorded_at_utc": r["recorded_at_utc"],
        **({"no_forecast_because": r["abstain_reasons"]} if m is None else {
            "home_win": round(m["p_home"], 4), "draw": round(m["p_draw"], 4),
            "away_win": round(m["p_away"], 4), "expected_home_goals": round(m["exp_home"], 2),
            "expected_away_goals": round(m["exp_away"], 2)}),
    }


def build(record: Record) -> MCPServer:
    server = MCPServer("notadegen", title="NotADegen forecast record", instructions=INSTRUCTIONS,
                       website_url="https://www.asahilamasherpa.com/notadegen/live",
                       log_level="WARNING")
    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True,
                                openWorldHint=False)

    @server.tool(annotations=read_only)
    def find_forecasts(club: str | None = None, opponent: str | None = None,
                       model: Model = "dixon_coles", model_version: str | None = None,
                       window: Window | None = None, kickoff_from: str | None = None,
                       kickoff_to: str | None = None, latest_only: bool = True,
                       limit: int = 20) -> dict[str, Any]:
        """Find recorded forecasts by club, model, window or kickoff date (UTC, YYYY-MM-DD, both
        ends included). By default gives the main model's latest forecast for each match, soonest
        kickoff first. It holds probabilities made before kickoff, never results."""
        rows = [r for r in record.forecasts if r["kind"] == "forecast"]
        clubs = {r[side] for r in rows for side in ("home", "away")}
        for name in (club, opponent):
            if name is not None:
                full = find_club(name, clubs)
                rows = [r for r in rows if full in (r["home"], r["away"])]
        rows = [r for r in rows if r["model"] == model]
        versions = sorted({r["model_version"] for r in rows})
        if model_version is None and "baseline_v1" in versions:
            model_version = "baseline_v1"
        if model_version is not None:
            rows = [r for r in rows if r["model_version"] == model_version]
        if window is not None:
            rows = [r for r in rows if r["horizon"] == window]
        if kickoff_from is not None:
            start = _day(kickoff_from, "kickoff_from")
            rows = [r for r in rows if datetime.fromisoformat(r["kickoff_utc"]).date() >= start]
        if kickoff_to is not None:
            end = _day(kickoff_to, "kickoff_to")
            rows = [r for r in rows if datetime.fromisoformat(r["kickoff_utc"]).date() <= end]
        if latest_only:
            rows = list({r["fixture_id"]: r for r in rows}.values())
        rows.sort(key=lambda r: (r["kickoff_utc"], r["home"], r["seq"]))
        shown = rows[: max(1, min(limit, MAX_ROWS))]
        out = {"found": len(rows), "shown": len(shown), "forecasts": [_summary(r) for r in shown]}
        if not rows:
            out["note"] = "No such forecast is in the record. Say so rather than estimating one."
        return out

    @server.tool(annotations=read_only)
    def get_forecast(record_id: str) -> dict[str, Any]:
        """One forecast in full from its record_id: goal and score chances, the settings and data it
        used, and where to find it in the public file."""
        wanted = record_id.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{8,64}", wanted):
            raise ToolError("A record_id is 8 to 64 characters, 0-9 and a-f.")
        found = [r for r in record.forecasts if r["record_hash"].startswith(wanted)]
        if len(found) != 1:
            raise ToolError(f"{len(found)} records match {record_id!r}.")
        r = found[0]
        out = _summary(r) | {
            "record_hash": r["record_hash"], "line_in_file": r["seq"] + 1,
            "file": RAW.format(repo=REPO, ref=record.ref, name="forecasts.jsonl"),
            "model_config": r["model_config"], "config_hash": r["config_hash"],
            "code_fingerprint": r["code_fingerprint"], "warnings": r["warnings"]}
        if not r["abstained"]:
            grid = r["score_matrix"][:-1]  # the last row and column hold "this many or more"
            scores = sorted(((p, h, a) for h, row in enumerate(grid)
                             for a, p in enumerate(row[:-1])), reverse=True)[:5]
            out |= {"over_2_5_goals": round(r["markets"]["p_over_2_5"], 4),
                    "both_teams_score": round(r["markets"]["p_btts"], 4),
                    "likeliest_scores": [{"score": f"{h}-{a}", "chance": round(p, 4)}
                                         for p, h, a in scores]}
        return out

    @server.tool(annotations=read_only)
    def season_chances(club: str | None = None, day: str | None = None) -> dict[str, Any]:
        """Each club's simulated chance of the title, top four and relegation, with a likely
        range of final points (low, middle, high). Gives the latest day unless one is named."""
        lines = record.load()["season.jsonl"]
        if not lines:
            raise ToolError("No season chances have been published yet.")
        days = [line["day"] for line in lines]
        if day is not None and _day(day, "day").isoformat() not in days:
            raise ToolError(f"No season chances for {day}. Days: {', '.join(days)}.")
        line = lines[-1] if day is None else lines[days.index(day)]
        clubs = line["clubs"]
        if club is not None:
            full = find_club(club, {c["club"] for c in clubs})
            clubs = [c for c in clubs if c["club"] == full]
        return {"day": line["day"], "made_at_utc": line["made_at_utc"], "days_available": days,
                "clubs": clubs}

    @server.tool(annotations=read_only)
    def model_scores(window: Window | None = None) -> dict[str, Any]:
        """Average scores of each model on finished matches, and the verdict under rules fixed in
        advance. Groups made by different code versions are kept apart: never add or average them.
        There are only averages, so a single match, club or type of match can't be scored."""
        board = record.load()["scoreboard.json"]
        groups = [c for c in board["cohorts"] if window is None or c["horizon"] == window]
        out: dict[str, Any] = {
            "score": "log loss on home/draw/away, lower is better",
            "groups": [{"window": c["horizon"], "code_version": c["code_fingerprint"],
                        "matches": c["matches"], "too_early_to_judge": c["matches"] < 100,
                        "models": {k: v["logloss_1x2"] for k, v in c["models"].items()}}
                       for c in groups],
            "verdicts": board.get("sequential", {}).get("comparisons", [])}
        if not groups:
            out["note"] = "No finished match has been scored for this window yet."
        return out

    @server.tool(annotations=read_only)
    def record_status() -> dict[str, Any]:
        """What the record covers and what it lacks: size, first and last forecast, missed windows,
        and the result of the hash-chain check."""
        files = record.load()
        rows = files["forecasts.jsonl"]
        cover = files["coverage.json"]
        return {
            "records": len(rows), "matches": len({r["fixture_id"] for r in rows}),
            "models": sorted({f"{r['model']}@{r['model_version']}" for r in rows}),
            "first_recorded_at_utc": rows[0]["recorded_at_utc"] if rows else None,
            "last_recorded_at_utc": rows[-1]["recorded_at_utc"] if rows else None,
            "hash_chain": "ok", "head": rows[-1]["record_hash"] if rows else None,
            "closed_windows": cover["totals"], "problem_windows": cover["windows"],
            "not_in_the_record": MISSING, "checked_at_utc": datetime.now(UTC).isoformat()}

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ref", default="ledger",
                        help="branch or commit to read; a commit gives the same answers every time")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9._-]+", args.ref):
        parser.error("--ref must be a branch name or a commit")
    build(Record(args.ref)).run()


if __name__ == "__main__":
    main()
