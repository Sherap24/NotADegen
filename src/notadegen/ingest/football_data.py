"""Manual, local-only import of football-data.co.uk season CSVs for cross-source checks.

football-data.co.uk's terms allow use by private individuals and exclude automated (bot,
scraper or AI) collection for commercial or data-training products. This project therefore never
downloads from it. If the owner downloads season files personally into a local folder, this
module compares their results with the reconciled openfootball tables. Nothing from these files
is written to the canonical tables, committed, or republished; only agreement counts are
reported.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from notadegen import ids
from notadegen.audit.coverage import _decode

# football-data.co.uk short names -> our canonical team keys (slug of the normalised name).
NAME_MAP = {
    "Man United": "manchester-united", "Man City": "manchester-city",
    "Nott'm Forest": "nottingham-forest", "Tottenham": "tottenham-hotspur",
    "Wolves": "wolverhampton-wanderers", "West Brom": "west-bromwich-albion",
    "West Ham": "west-ham-united", "Newcastle": "newcastle-united",
    "Brighton": "brighton-hove-albion", "Leicester": "leicester-city",
    "Norwich": "norwich-city", "Stoke": "stoke-city", "Swansea": "swansea-city",
    "Cardiff": "cardiff-city", "Hull": "hull-city", "QPR": "queens-park-rangers",
    "Sheffield United": "sheffield-united", "Sheffield Weds": "sheffield-wednesday",
    "Leeds": "leeds-united", "Huddersfield": "huddersfield-town", "Ipswich": "ipswich-town",
    "Luton": "luton-town", "Birmingham": "birmingham-city", "Blackburn": "blackburn-rovers",
    "Bolton": "bolton-wanderers", "Wigan": "wigan-athletic", "Coventry": "coventry-city",
    "Charlton": "charlton-athletic", "Derby": "derby-county", "Bradford": "bradford-city",
}


def team_id_for(name: str) -> str:
    return ids.make_id("team", NAME_MAP.get(name.strip(), ids.slugify(name)))


def _parse_date(s: str) -> date:
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(s.strip(), fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognised date {s!r}")


def read_results(raw: bytes) -> list[dict]:
    """Header-driven: column positions change between seasons."""
    rows = []
    for r in csv.DictReader(io.StringIO(_decode(raw))):
        if not (r.get("HomeTeam") or "").strip():
            continue
        rows.append({
            "date": _parse_date(r["Date"]), "home": r["HomeTeam"].strip(),
            "away": r["AwayTeam"].strip(),
            "home_team_id": team_id_for(r["HomeTeam"]), "away_team_id": team_id_for(r["AwayTeam"]),
            "fthg": int(r["FTHG"]) if r.get("FTHG", "").strip() else None,
            "ftag": int(r["FTAG"]) if r.get("FTAG", "").strip() else None,
            "time": (r.get("Time") or "").strip() or None,
        })
    return rows


@dataclass
class FDReconciliation:
    files: int = 0
    rows: int = 0
    matched: int = 0
    ft_agree: int = 0
    unmatched: list[str] = field(default_factory=list)
    mismatches: list[str] = field(default_factory=list)
    time_compared: int = 0
    time_agree: int = 0

    @property
    def agreement(self) -> float | None:
        return self.ft_agree / self.matched if self.matched else None


def reconcile_folder(folder: Path, reconciled: list[dict]) -> FDReconciliation:
    """Compare every *.csv in ``folder`` with reconciled match dicts that carry home_team_id,
    away_team_id, kickoff_date_local, kickoff_time_local, fthg, ftag."""
    index = {(m["home_team_id"], m["away_team_id"], m["kickoff_date_local"]): m
             for m in reconciled}
    out = FDReconciliation()
    for path in sorted(Path(folder).glob("*.csv")):
        out.files += 1
        for r in read_results(path.read_bytes()):
            out.rows += 1
            m = index.get((r["home_team_id"], r["away_team_id"], r["date"]))
            if m is None:
                out.unmatched.append(f"{path.name}: {r['date']} {r['home']} v {r['away']}")
                continue
            out.matched += 1
            if (r["fthg"], r["ftag"]) == (m["fthg"], m["ftag"]):
                out.ft_agree += 1
            else:
                out.mismatches.append(
                    f"{r['date']} {r['home']} v {r['away']}: football-data {r['fthg']}-"
                    f"{r['ftag']}, openfootball {m['fthg']}-{m['ftag']}")
            if r["time"] and m.get("kickoff_time_local"):
                out.time_compared += 1
                out.time_agree += r["time"] == m["kickoff_time_local"]
    return out
