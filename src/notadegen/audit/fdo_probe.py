"""Which richer fields does *your* football-data.org plan actually return?

Third-party articles say the free tier has no lineups, bookings, substitutions or match
statistics (those are reported as paid add-ons). This replaces that claim with a measurement:
one request to ``/v4/matches/{id}`` for the most recent finished match in the latest stored
snapshot, then a report of which fields are absent, empty or filled. Only field names and item
counts are reported, never values, so the output is safe to share.
"""

from __future__ import annotations

from typing import Any

FIELDS: dict[str, str] = {
    "homeTeam.lineup": "starting XI",
    "homeTeam.bench": "substitutes named",
    "homeTeam.formation": "formation",
    "homeTeam.coach": "coach",
    "homeTeam.statistics": "team match statistics (shots, corners, ...)",
    "awayTeam.lineup": "starting XI",
    "awayTeam.statistics": "team match statistics",
    "goals": "goal events (scorer, minute)",
    "bookings": "cards",
    "substitutions": "substitutions",
    "penalties": "penalty events",
    "referees": "referees",
    "odds": "odds (not used: paper-only project)",
    "score.halfTime": "half-time score",
    "score.regularTime": "90-minute score (cups)",
    "score.extraTime": "extra-time score (cups)",
    "venue": "venue",
    "attendance": "attendance",
}
STAT_KEYS = ("corner_kicks", "shots", "shots_on_goal", "shots_off_goal", "fouls",
             "yellow_cards", "ball_possession", "offsides", "saves")


def _get(obj: Any, dotted: str) -> tuple[bool, Any]:
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False, None
        cur = cur[part]
    return True, cur


def describe(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, list | dict):
        return f"{len(value)} items" if value else "empty"
    if isinstance(value, str):
        return "text" if value.strip() else "empty"
    return "value"


def field_coverage(match: dict) -> dict[str, dict]:
    out = {}
    for path, meaning in FIELDS.items():
        present, value = _get(match, path)
        out[path] = {"meaning": meaning, "status": describe(value) if present else "absent"}
    present, stats = _get(match, "homeTeam.statistics")
    if present and isinstance(stats, dict):
        out["homeTeam.statistics"]["keys_found"] = sorted(k for k in STAT_KEYS if k in stats)
    return out


def latest_finished_id(matches_doc: dict) -> int | None:
    done = [m for m in matches_doc.get("matches", []) if m.get("status") == "FINISHED"
            and m.get("id") is not None]
    if not done:
        return None
    return max(done, key=lambda m: m.get("utcDate") or "")["id"]


def probe(client, competition: str, matches_doc: dict) -> dict:
    mid = latest_finished_id(matches_doc)
    if mid is None:
        return {"error": "no finished match in the stored snapshot"}
    res = client.get(f"matches/{mid}")
    list_cov = field_coverage((matches_doc.get("matches") or [{}])[0])
    return {"competition": competition, "match_id": mid,
            "requests_sent": client.requests_sent,
            "single_match_endpoint": field_coverage(res.data),
            "competition_list_endpoint": list_cov,
            "note": "Statuses only, no values. 'absent' means the plan did not return the field."}
