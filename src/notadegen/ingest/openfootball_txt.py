"""Parser for openfootball ``football.txt`` league files (CC0).

Example: england/2024-25/1-premierleague.txt.

Observed in the real files (openfootball/england, commit c889666, fetched 2026-12-09):

* A header such as ``# Date  Sat Aug 19 2000 - Sat May 19 2001`` gives the years.
* ``▪ Matchday N`` starts a round; a date line (``Sat Aug 17``, ``Fri Aug 16 2024``) sets the day.
* Two match-line layouts exist:
  - older seasons: ``15:00  Charlton Athletic   4-0 (2-0)  Manchester City``
  - newer seasons: ``15:00  Arsenal FC  v Wolverhampton Wanderers FC  2-0 (1-0)``
* A kickoff time applies to following lines that leave the time column blank, until the next
  time or date. The half-time score in brackets is sometimes absent.
* Unplayed fixtures (current season) use the ``v`` layout with no score.
* From 2025/26 the files say ``# Dates``, label rounds ``▪ Regular Season - N`` (normalised to
  ``Matchday N``) and add goal-scorer notes in brackets under a match, sometimes over two lines.

Times are UK local (Europe/London): every 14:00 kickoff in 2021/22 and 2024/25 is on a Sunday
(the broadcast slot), final-day kickoffs are 16:00 and spot checks match published UK kickoffs.
"""

from __future__ import annotations

import re
from datetime import date

from notadegen import ids
from notadegen.ingest.openfootball import ParseResult, TeamResolver, _validate
from notadegen.schema import SCHEMA_VERSION
from notadegen.snapshots import Snapshot
from notadegen.timeutil import local_to_utc

SOURCE = "openfootball-txt"
_MONTHS = {m: i for i, m in enumerate(
    "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), start=1)}
_HEADER_DATES = re.compile(
    r"^#\s*Dates?\s+\w{3}\s+(\w{3})\s+\d{1,2}\s+(\d{4})\s+-\s+\w{3}\s+\w{3}\s+\d{1,2}\s+(\d{4})")
_ROUND = re.compile(r"^\s*(?:▪\s*)?(?:Matchday\s+|Regular Season\s*-\s*)(\d+)\s*$")
_DATE = re.compile(r"^\s*(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+(\w{3})\s+(\d{1,2})(?:\s+(\d{4}))?\s*$")
_TIME = r"(?:(?P<time>\d{1,2}[:.]\d{2})\s+)?"
_SCORE = r"(?P<ft>\d+-\d+)(?:\s+\((?P<ht>\d+-\d+)\))?"
_MATCH_V = re.compile(
    rf"^\s*{_TIME}(?P<t1>\S.*?)\s+v\s+(?P<t2>\S.*?)(?:\s+{_SCORE})?\s*$")
_MATCH_OLD = re.compile(rf"^\s*{_TIME}(?P<t1>\S.*?)\s+{_SCORE}\s+(?P<t2>\S.*?)\s*$")


def _pair(s: str | None) -> list[int] | None:
    if not s:
        return None
    h, a = s.split("-")
    return [int(h), int(a)]


def parse_league_txt(
    raw: bytes,
    *,
    competition_id: str,
    season_id: str,
    kickoff_tz: str,
    snapshot: Snapshot,
    resolver: TeamResolver,
) -> ParseResult:
    text = raw.decode("utf-8")
    fixtures, results, issues = [], [], []
    prov = {"source": SOURCE, "snapshot_id": snapshot.snapshot_id,
            "retrieved_at_utc": snapshot.observed_at_utc, "schema_version": SCHEMA_VERSION}
    start_month = start_year = end_year = None
    round_label: str | None = None
    day: date | None = None
    cur_time: str | None = None
    n = 0
    in_scorers = False
    for lineno, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        # Goal-scorer notes (newer files): "(Name 37', ...;" possibly continued on later lines.
        if in_scorers or line.strip().startswith("("):
            in_scorers = not line.rstrip().endswith(")")
            continue
        if m := _HEADER_DATES.match(line):
            start_month = _MONTHS[m.group(1)]
            start_year, end_year = int(m.group(2)), int(m.group(3))
            continue
        if line.lstrip().startswith(("=", "#")):
            continue
        if m := _ROUND.match(line):
            round_label, cur_time = f"Matchday {m.group(1)}", None
            continue
        if m := _DATE.match(line):
            month, dom = _MONTHS[m.group(2)], int(m.group(3))
            if m.group(4):
                year = int(m.group(4))
            elif start_year is None:
                issues.append(f"line {lineno}: date before season header")
                continue
            else:
                year = start_year if month >= start_month else end_year
            day, cur_time = date(year, month, dom), None
            continue
        m = _MATCH_V.match(line) or _MATCH_OLD.match(line)
        if not m or day is None:
            issues.append(f"line {lineno}: unparsed: {line.strip()!r}")
            continue
        if m.group("time"):
            cur_time = m.group("time").replace(".", ":").zfill(5)
        t1, t2 = m.group("t1").strip(), m.group("t2").strip()
        home, away = resolver.resolve(t1), resolver.resolve(t2)
        # League fixtures are keyed without the round: a (season, home, away) pair is unique and
        # a postponed match must keep its ID even if a source relabels its round.
        fixture_id = ids.make_id("fixture", ids.fixture_key(competition_id, season_id, home, away))
        phases = {}
        if ft := _pair(m.group("ft")):
            phases["FT"] = ft
            if ht := _pair(m.group("ht")):
                phases["HT"] = ht
        fixtures.append({
            "fixture_id": fixture_id, "competition_id": competition_id, "season_id": season_id,
            "stage": "regular_season", "round": round_label, "leg": None,
            "home_team_id": home, "away_team_id": away, "neutral_venue": False,
            "kickoff_utc": local_to_utc(day, cur_time, kickoff_tz),
            "kickoff_date_local": day, "kickoff_time_local": cur_time, "kickoff_tz": kickoff_tz,
            "kickoff_time_known": cur_time is not None,
            "status": "played" if "FT" in phases else "scheduled",
            "original_date_local": None, **prov,
        })
        mdict = {"date": day.isoformat(), "team1": t1, "team2": t2}
        problems = _validate(n, mdict, phases)
        n += 1
        issues.extend(problems)
        if any("invalid" in p for p in problems):
            continue
        for phase, (hg, ag) in phases.items():
            results.append({"fixture_id": fixture_id, "phase": phase,
                            "home_goals": hg, "away_goals": ag, **prov})
    return ParseResult(fixtures, results, issues)
