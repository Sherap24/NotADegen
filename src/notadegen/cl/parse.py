"""Parser for openfootball ``cl.txt`` (Football.TXT, CC0).

Observed in every season file 2011-12 to 2025-26 at the pinned commit:

* Section lines start with ``▪``: ``Group A`` (``Gruppe G/H`` in three seasons),
  ``Group, Matchday N`` (no group letter), ``League, Matchday N`` (2024-25 on), ``Playoffs,
  Matchday N``, and knockout rounds ``Round of 16``, ``Quarterfinals``, ``Semifinals``,
  ``Final``, optionally prefixed ``Finals, ``.
* Match lines always use ``Home (CCC) v Away (CCC)`` with a three-letter country code.
* Score layouts (counts over all seasons): ``2-1 (1-0)`` (1,862), ``2-1`` with no half time
  (111), ``2-2 a.e.t. (1-1, 0-0)`` (12), ``1-4 pen. 0-1 a.e.t. (0-1, 0-1)`` (11) and one
  ``4-3 pen. 1-0 a.e.t. (1-0)``.
* After ``a.e.t.`` the brackets hold the **90-minute** score, then the half-time score. Checked
  against a known match: Liverpool v PSG, 11 March 2025, ``1-4 pen. 0-1 a.e.t. (0-1, 0-1)``: PSG
  won 1-0 at Anfield in normal time, the tie went to extra time at 1-1 on aggregate and PSG won
  the shoot-out 4-1. (This corrects the track A note, which read the brackets as the first-leg
  score.)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from notadegen.ingest.openfootball_txt import _DATE, _HEADER_DATES, _MONTHS

_SECTION = re.compile(r"^\s*▪\s*(?P<label>.+?)\s*$")
_MATCH = re.compile(
    r"^\s*(?:(?P<time>\d{1,2}[:.]\d{2})\s+)?(?P<t1>\S.*?\([A-Z]{3}\))\s+v\s+"
    r"(?P<t2>\S.*?\([A-Z]{3}\))\s*(?P<score>.*?)\s*$")
_P = r"(\d+)-(\d+)"
_SCORE_PLAIN = re.compile(rf"^{_P}(?:\s+\({_P}\))?$")
_SCORE_AET = re.compile(rf"^(?:{_P}\s+pen\.\s+)?{_P}\s+a\.e\.t\.\s+\({_P}(?:,\s*{_P})?\)$")

KNOCKOUT_ROUNDS = {"round of 16": "Round of 16", "quarterfinals": "Quarter-finals",
                   "semifinals": "Semi-finals", "final": "Final"}


@dataclass
class ParsedSeason:
    season: str
    matches: list[dict] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


def classify_section(label: str) -> tuple[str, str] | None:
    """Return (stage, round label) for a section header, or None if unknown."""
    s = label.strip()
    low = s.lower()
    if low.startswith("finals,"):
        low = low.split(",", 1)[1].strip()
    if low in KNOCKOUT_ROUNDS:
        return ("final" if low == "final" else "knockout"), KNOCKOUT_ROUNDS[low]
    if m := re.match(r"^(?:group|gruppe)\s+([a-h])$", low):
        return "group", f"Group {m.group(1).upper()}"
    if m := re.match(r"^group,\s*matchday\s+(\d+)$", low):
        return "group", f"Group stage MD{m.group(1)}"
    if m := re.match(r"^league,\s*matchday\s+(\d+)$", low):
        return "league", f"League phase MD{m.group(1)}"
    if m := re.match(r"^playoffs?,\s*matchday\s+(\d+)$", low):
        return "playoff", f"Knockout play-off MD{m.group(1)}"
    return None


def parse_score(text: str) -> dict | None:
    """Parse a score field. Returns {} for an unplayed match and None if unrecognised."""
    t = text.strip()
    if not t:
        return {}
    if m := _SCORE_PLAIN.match(t):
        g = [int(x) if x is not None else None for x in m.groups()]
        return {"ft90": (g[0], g[1]), "ht": (g[2], g[3]) if g[2] is not None else None,
                "aet": None, "pen": None}
    if m := _SCORE_AET.match(t):
        g = [int(x) if x is not None else None for x in m.groups()]
        pen = (g[0], g[1]) if g[0] is not None else None
        return {"pen": pen, "aet": (g[2], g[3]), "ft90": (g[4], g[5]),
                "ht": (g[6], g[7]) if g[6] is not None else None}
    return None


def parse_cl_txt(raw: bytes, season: str) -> ParsedSeason:
    out = ParsedSeason(season)
    start_month = start_year = end_year = None
    stage = round_label = None
    day: date | None = None
    cur_time: str | None = None
    for lineno, line in enumerate(raw.decode("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        if m := _HEADER_DATES.match(line):
            start_month = _MONTHS[m.group(1)]
            start_year, end_year = int(m.group(2)), int(m.group(3))
            continue
        if line.lstrip().startswith(("=", "#")):
            continue
        if m := _SECTION.match(line):
            cls = classify_section(m.group("label"))
            if cls is None:
                out.issues.append(f"line {lineno}: unknown section {m.group('label')!r}")
                stage = round_label = None
            else:
                stage, round_label = cls
            cur_time = None
            continue
        if m := _DATE.match(line):
            month, dom = _MONTHS[m.group(2)], int(m.group(3))
            if m.group(4):
                year = int(m.group(4))
            elif start_year is None:
                out.issues.append(f"line {lineno}: date before season header")
                continue
            else:
                year = start_year if month >= start_month else end_year
            day, cur_time = date(year, month, dom), None
            continue
        m = _MATCH.match(line)
        if not m or day is None or stage is None:
            out.issues.append(f"line {lineno}: unparsed: {line.strip()!r}")
            continue
        if m.group("time"):
            cur_time = m.group("time").replace(".", ":").zfill(5)
        score = parse_score(m.group("score"))
        if score is None:
            out.issues.append(f"line {lineno}: unrecognised score {m.group('score')!r}")
            continue
        if score.get("aet") and score.get("ht") is None:
            out.issues.append(f"line {lineno}: a.e.t. with one bracketed score; read as the "
                              f"90-minute score (half time missing): {line.strip()!r}")
        out.matches.append({"season": season, "stage": stage, "round": round_label,
                            "date": day, "time": cur_time, "home_raw": m.group("t1").strip(),
                            "away_raw": m.group("t2").strip(), "line": lineno, **score})
    return out
