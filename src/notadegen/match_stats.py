"""Research-only match statistics and historical odds from football-data.co.uk CSVs that the
owner downloaded **by hand**.

football-data.co.uk's terms allow use by private individuals and exclude automated (bot,
scraper or AI) collection. This module therefore never downloads anything: it reads ``*.csv``
files from a local folder the owner filled personally (docs/match_stats.md).

What it stores, and where
    ``<data>/research_stats/match_stats.csv`` (git-ignored, like all of ``data/``): one row per
    match with shots, shots on target, corners, fouls, cards, referee and historical odds (1X2
    pre-closing and closing, over/under 2.5, Asian handicap) in separate, clearly named columns,
    plus provenance on every row (source, file name, file SHA-256, import time, season, row).
    The store is separate from the canonical tables and from every model input: nothing in
    ``models/``, ``evaluation/``, ``matches.py`` or ``prospective.py`` reads it. Odds are
    research/benchmark fields only; nothing here places, sizes or ranks bets.

Rules
    * Header-driven (column positions and names change between seasons); UTF-8, UTF-8 with BOM
      and latin-1 files; trailing empty rows ignored; ``dd/mm/yy`` and ``dd/mm/yyyy`` dates.
    * Only ``Div == E0`` (Premier League) unless ``allow_other_divisions=True``.
    * Team names resolve to the canonical PL team table through the reviewed football-data
      name map; an unmapped name is an error and is never guessed.
    * All or nothing per file: a file with any error stores no rows.
    * Re-importing the same file (same SHA-256) is a no-op. A *different* file that contains the
      same match (division, date, home, away) supersedes the older row, so the weekly-updated
      current-season file can be re-imported; this is reported.
    * Every row gets ``usable_from_utc`` from the retrospective availability policy
      (``RETRO_V1``): kickoff + 3h, or the end of the local match day + 30 min when the file has
      no kickoff time.

Usage (the CLI command ``import-match-stats`` wraps ``cli_import``)::

    uv run python -m notadegen.match_stats --dir C:\\path\\to\\football-data [--data-dir data]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from notadegen.audit.coverage import _decode
from notadegen.availability import RETRO_V1
from notadegen.ingest.football_data import _parse_date, team_id_for
from notadegen.timeutil import local_to_utc, require_utc

SOURCE = "football-data.co.uk (manual download)"
TZ = "Europe/London"  # football-data.co.uk kick-off times for English leagues are UK local
PL_DIV = "E0"
STORE_DIR = "research_stats"
STORE_FILE = "match_stats.csv"
REPORT_FILE = "match_stats_import.json"
DATE_TOLERANCE_DAYS = 1

RESTRICTIONS = (
    "football-data.co.uk data, downloaded by hand by the owner for private, non-commercial "
    "research. Automated collection is excluded by the site's terms, so this project never "
    "downloads it. The imported rows live only under data/ (git-ignored): never commit, publish "
    "or redistribute them. They are research fields, not model inputs; odds are benchmark fields "
    "only and nothing here places, sizes or ranks bets."
)

# research column -> football-data.co.uk header names, first present wins (older seasons used
# HG/AG/Res and the Betbrain 'Bb*' aggregates; newer seasons use FTHG/FTAG/FTR and Max/Avg).
RESULT_FIELDS: dict[str, tuple[str, ...]] = {
    "fthg": ("FTHG", "HG"), "ftag": ("FTAG", "AG"), "ftr": ("FTR", "Res"),
    "hthg": ("HTHG",), "htag": ("HTAG",),
}
STAT_FIELDS: dict[str, tuple[str, ...]] = {
    "home_shots": ("HS",), "away_shots": ("AS",),
    "home_shots_on_target": ("HST",), "away_shots_on_target": ("AST",),
    "home_corners": ("HC",), "away_corners": ("AC",),
    "home_fouls": ("HF",), "away_fouls": ("AF",),
    "home_yellow": ("HY",), "away_yellow": ("AY",),
    "home_red": ("HR",), "away_red": ("AR",),
}


def _odds_fields() -> dict[str, tuple[str, ...]]:
    out: dict[str, tuple[str, ...]] = {}
    # 1X2. "pre" = football-data.co.uk's pre-closing collection (Friday afternoon for weekend
    # games, Tuesday for midweek); "close" = the last quote before kick-off.
    books_pre = {"b365": ("B365{}",), "pinnacle": ("PS{}", "P{}"), "max": ("Max{}", "BbMx{}"),
                 "avg": ("Avg{}", "BbAv{}")}
    books_close = {"b365": ("B365C{}",), "pinnacle": ("PSC{}",), "max": ("MaxC{}",),
                   "avg": ("AvgC{}",)}
    for timing, books in (("pre", books_pre), ("close", books_close)):
        for book, pats in books.items():
            for side, code in (("home", "H"), ("draw", "D"), ("away", "A")):
                out[f"odds_1x2_{timing}_{book}_{side}"] = tuple(p.format(code) for p in pats)
    # Over/under 2.5 goals.
    ou_pre = {"b365": ("B365{}2.5",), "pinnacle": ("P{}2.5",), "max": ("Max{}2.5", "BbMx{}2.5"),
              "avg": ("Avg{}2.5", "BbAv{}2.5")}
    ou_close = {"b365": ("B365C{}2.5",), "pinnacle": ("PC{}2.5",), "max": ("MaxC{}2.5",),
                "avg": ("AvgC{}2.5",)}
    for timing, books in (("pre", ou_pre), ("close", ou_close)):
        for book, pats in books.items():
            for side, code in (("over", ">"), ("under", "<")):
                out[f"odds_ou25_{timing}_{book}_{side}"] = tuple(p.format(code) for p in pats)
    # Asian handicap: the line (home handicap) and home/away prices.
    out["ah_pre_line"] = ("AHh", "BbAHh")
    out["ah_close_line"] = ("AHCh",)
    ah_pre = {"b365": ("B365AH{}",), "pinnacle": ("PAH{}",), "max": ("MaxAH{}", "BbMxAH{}"),
              "avg": ("AvgAH{}", "BbAvAH{}")}
    ah_close = {"b365": ("B365CAH{}",), "pinnacle": ("PCAH{}",), "max": ("MaxCAH{}",),
                "avg": ("AvgCAH{}",)}
    for timing, books in (("pre", ah_pre), ("close", ah_close)):
        for book, pats in books.items():
            for side, code in (("home", "H"), ("away", "A")):
                out[f"odds_ah_{timing}_{book}_{side}"] = tuple(p.format(code) for p in pats)
    return out


ODDS_FIELDS = _odds_fields()
NUMERIC_FIELDS = {**RESULT_FIELDS, **STAT_FIELDS, **ODDS_FIELDS}
NUMERIC_FIELDS.pop("ftr")
TEXT_FIELDS = {"ftr": RESULT_FIELDS["ftr"], "referee": ("Referee",)}
RESEARCH_COLUMNS = ["referee", *STAT_FIELDS, *ODDS_FIELDS]
REQUIRED_HEADERS = {"Div": ("Div",), "Date": ("Date",), "HomeTeam": ("HomeTeam", "HT"),
                    "AwayTeam": ("AwayTeam", "AT"), "FTHG": RESULT_FIELDS["fthg"],
                    "FTAG": RESULT_FIELDS["ftag"]}

PROVENANCE = ["source", "source_file", "file_sha256", "imported_at_utc", "season", "row_number"]
IDENTITY = ["div", "match_date", "kickoff_time_local", "kickoff_utc", "usable_from_utc",
            "availability_policy", "home_name", "away_name", "home_team_id", "away_team_id",
            "fixture_id", "canonical_date_offset_days", "canonical_score_agrees"]
COLUMNS = [*PROVENANCE, *IDENTITY, "fthg", "ftag", "ftr", "hthg", "htag", *RESEARCH_COLUMNS]
KEY = ["div", "match_date", "home_name", "away_name"]
_DATETIME_COLS = ("imported_at_utc", "kickoff_utc", "usable_from_utc")


class MatchStatsError(ValueError):
    pass


# --- file parsing --------------------------------------------------------------------------------
def season_from_name(name: str) -> str | None:
    """'E0_2425.csv' or '2425.csv' -> '2024/25' (the two halves must be consecutive years)."""
    for m in re.finditer(r"(?<!\d)(\d{2})(\d{2})(?!\d)", Path(name).stem):
        a, b = m.groups()
        if (int(a) + 1) % 100 == int(b):
            century = "19" if int(a) > 90 else "20"
            return f"{century}{a}/{b}"
    return None


def _season_window(season: str) -> tuple[date, date]:
    start = int(season[:4])
    return date(start, 7, 1), date(start + 1, 8, 31)  # 2019/20 finished in late July 2020


def read_rows(raw: bytes) -> tuple[list[str], list[tuple[int, dict[str, str]]], list[str]]:
    """Return (header, [(data row number, {header: cell})], warnings). Blank rows are dropped;
    duplicate header names keep their first occurrence."""
    reader = csv.reader(io.StringIO(_decode(raw)))
    try:
        header = [h.strip().lstrip("\ufeff") for h in next(reader)]
    except StopIteration as exc:
        raise MatchStatsError("empty file") from exc
    warnings = []
    seen: set[str] = set()
    keep: list[int] = []
    for j, h in enumerate(header):
        if not h:
            continue
        if h in seen:
            warnings.append(f"duplicate column {h!r}: first occurrence used")
            continue
        seen.add(h)
        keep.append(j)
    rows = []
    for i, cells in enumerate(reader, start=1):
        if not any(c.strip() for c in cells):
            continue
        rows.append((i, {header[j]: (cells[j].strip() if j < len(cells) else "") for j in keep}))
    return [header[j] for j in keep], rows, warnings


def _pick(header: list[str], names: tuple[str, ...]) -> str | None:
    return next((n for n in names if n in header), None)


def _number(value: str, col: str, row: int, errors: list[str], *, odds: bool) -> float:
    if value == "":
        return np.nan
    try:
        x = float(value)
    except ValueError:
        errors.append(f"row {row}: {col}={value!r} is not a number")
        return np.nan
    if not np.isfinite(x) or (not odds and (x < 0 or x != int(x))):
        errors.append(f"row {row}: {col}={value!r} is not a non-negative whole number")
        return np.nan
    if odds and x <= 1.0 and not col.startswith(("AH", "BbAH")):
        errors.append(f"row {row}: {col}={value!r} is not a valid decimal price (> 1)")
        return np.nan
    return x


def _parse_time(value: str) -> str | None:
    value = value.strip()
    if not value:
        return None
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", value)
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError(f"unrecognised time {value!r}")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


# --- canonical lookups ----------------------------------------------------------------------------
class Canonical:
    """PL canonical teams, fixtures and FT results (from ``store.read_tables``)."""

    def __init__(self, tables: dict[str, list[dict]]):
        from notadegen.matches import match_frame
        self.team_ids = {t["team_id"] for t in tables.get("team", [])}
        self.by_pair: dict[tuple[str, str], list[dict]] = {}
        if tables.get("fixture"):
            times = {f["fixture_id"]: f.get("kickoff_time_local") for f in tables["fixture"]
                     if f["source"] == "reconciled"}
            frame = match_frame(tables, RETRO_V1)
            for r in frame.to_dict("records"):
                r["kickoff_time_local"] = times.get(r["fixture_id"])
                self.by_pair.setdefault((r["home_team_id"], r["away_team_id"]), []).append(r)

    def find(self, home: str, away: str, day: date) -> tuple[dict | None, int | None]:
        best, off = None, None
        for r in self.by_pair.get((home, away), []):
            d = (r["kickoff_date_local"] - day).days
            if abs(d) <= DATE_TOLERANCE_DAYS and (off is None or abs(d) < abs(off)):
                best, off = r, d
        return best, off


# --- one file -------------------------------------------------------------------------------------
def parse_file(path: Path, canon: Canonical, *, now: datetime,
               allow_other_divisions: bool = False) -> tuple[pd.DataFrame, dict]:
    """Validate one CSV. Returns (rows, file report); rows are empty when the file has errors."""
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    rep: dict = {"file": path.name, "sha256": sha, "season": season_from_name(path.name),
                 "status": "rejected", "rows": 0, "errors": [], "warnings": []}
    errors, warnings = rep["errors"], rep["warnings"]
    season = rep["season"]
    if season is None:
        errors.append("no season code in the file name (expected e.g. E0_2425.csv or 2425.csv)")
        return pd.DataFrame(columns=COLUMNS), rep
    try:
        header, rows, w = read_rows(raw)
    except (MatchStatsError, csv.Error) as exc:
        errors.append(f"unreadable CSV: {exc}")
        return pd.DataFrame(columns=COLUMNS), rep
    warnings.extend(w)
    req = {k: _pick(header, v) for k, v in REQUIRED_HEADERS.items()}
    missing_req = [k for k, v in req.items() if v is None]
    if missing_req:
        errors.append(f"missing required columns: {missing_req}")
        return pd.DataFrame(columns=COLUMNS), rep
    if not rows:
        errors.append("no data rows")
        return pd.DataFrame(columns=COLUMNS), rep
    src = {c: _pick(header, names) for c, names in {**NUMERIC_FIELDS, **TEXT_FIELDS}.items()}
    rep["columns_absent"] = sorted(c for c in RESEARCH_COLUMNS if src[c] is None)
    known = {n for names in [*NUMERIC_FIELDS.values(), *TEXT_FIELDS.values(),
                             *REQUIRED_HEADERS.values()] for n in names} | {"Time"}
    rep["columns_not_imported"] = sorted(h for h in header if h not in known)
    lo, hi = _season_window(season)

    divs = sorted({r[req["Div"]] for _, r in rows})
    rep["divisions"] = divs
    other = [d for d in divs if d != PL_DIV]
    if other and not allow_other_divisions:
        errors.append(f"division(s) {other} are not the Premier League (E0); only E0 files are "
                      "imported unless allow_other_divisions=True")
        return pd.DataFrame(columns=COLUMNS), rep

    out, unmapped = [], set()
    imported_at = require_utc(now).isoformat()
    for i, r in rows:
        div = r[req["Div"]]
        home, away = r[req["HomeTeam"]], r[req["AwayTeam"]]
        if not home or not away:
            errors.append(f"row {i}: missing team name")
            continue
        try:
            day = _parse_date(r[req["Date"]])
        except ValueError as exc:
            errors.append(f"row {i}: {exc}")
            continue
        if not lo <= day <= hi:
            errors.append(f"row {i}: date {day} outside season {season} (check the file name)")
        try:
            hhmm = _parse_time(r.get("Time", ""))
        except ValueError as exc:
            errors.append(f"row {i}: {exc}")
            hhmm = None
        hid, aid = team_id_for(home), team_id_for(away)
        for name, tid in ((home, hid), (away, aid)):
            if tid not in canon.team_ids:
                if div == PL_DIV:
                    unmapped.add(name)
        if div != PL_DIV:
            hid = hid if hid in canon.team_ids else None
            aid = aid if aid in canon.team_ids else None
        rec = {"source": SOURCE, "source_file": path.name, "file_sha256": sha,
               "imported_at_utc": imported_at, "season": season, "row_number": i,
               "div": div, "match_date": day.isoformat(), "kickoff_time_local": hhmm,
               "home_name": home, "away_name": away, "home_team_id": hid, "away_team_id": aid,
               "availability_policy": RETRO_V1.name}
        for col, name in src.items():
            if col in TEXT_FIELDS:
                rec[col] = (r.get(name) or None) if name else None
            else:
                rec[col] = (np.nan if name is None else
                            _number(r.get(name, ""), name, i, errors,
                                    odds=col.startswith(("odds_", "ah_"))))
        if np.isnan(rec["fthg"]) or np.isnan(rec["ftag"]):
            errors.append(f"row {i}: no full-time score")
        ko = local_to_utc(day, hhmm, TZ)
        rec["kickoff_utc"] = ko.isoformat() if ko else None
        rec["usable_from_utc"] = RETRO_V1.result_available_at(ko, day, TZ).isoformat()
        out.append(rec)
    if unmapped:
        errors.append("unmapped team names (add them to NAME_MAP in ingest/football_data.py "
                      f"after checking; never guessed): {sorted(unmapped)}")
    df = pd.DataFrame(out, columns=COLUMNS)

    dup = df[df.duplicated(["div", "match_date", "home_name", "away_name"], keep=False)]
    rep["duplicates"] = sorted({f"{d} {h} v {a}" for d, h, a in
                                dup[["match_date", "home_name", "away_name"]].itertuples(
                                    index=False)})
    if rep["duplicates"]:
        errors.append(f"duplicate matches (same date, home, away): {rep['duplicates']}")

    for side in ("home", "away"):
        bad = df[df[f"{side}_shots_on_target"] > df[f"{side}_shots"]]
        if len(bad):
            warnings.append(f"{len(bad)} row(s) with {side} shots on target > shots (rows "
                            f"{bad['row_number'].tolist()[:10]}); kept as in the source")

    if not errors:
        _match_canonical(df, canon, rep)
    rep["coverage"] = coverage(df) if len(df) else {}
    rep["missing_values"] = {c: int(df[c].isna().sum()) for c in RESEARCH_COLUMNS
                             if c not in rep.get("columns_absent", []) and df[c].isna().any()}
    rep["availability"] = {
        "policy": RETRO_V1.name, "rows_with_kickoff_time": int(df["kickoff_utc"].notna().sum()),
        "rows_end_of_local_day": int(df["kickoff_utc"].isna().sum()),
        "rule": "usable_from_utc = kickoff + 2h30 + 30 min; without a kickoff time, end of the "
                "local (Europe/London) match day + 30 min"}
    if errors:
        return pd.DataFrame(columns=COLUMNS), rep
    rep["rows"] = len(df)
    return df, rep


def _match_canonical(df: pd.DataFrame, canon: Canonical, rep: dict) -> None:
    fm = {"exact": 0, "shifted": [], "unmatched": [], "not_checked_other_division": 0}
    sc = {"compared": 0, "agree": 0, "mismatches": []}
    kt = {"compared": 0, "agree": 0, "differences": []}
    fids, offs, agrees = [], [], []
    for r in df.itertuples(index=False):
        label = f"{r.match_date} {r.home_name} v {r.away_name}"
        if r.div != PL_DIV or r.home_team_id is None or r.away_team_id is None:
            fm["not_checked_other_division"] += 1
            fids.append(None)
            offs.append(None)
            agrees.append(None)
            continue
        m, off = canon.find(r.home_team_id, r.away_team_id, date.fromisoformat(r.match_date))
        if m is None:
            fm["unmatched"].append(label)
            fids.append(None)
            offs.append(None)
            agrees.append(None)
            continue
        fids.append(m["fixture_id"])
        offs.append(off)
        if off:
            fm["shifted"].append(f"{label}: canonical date {m['kickoff_date_local']}")
        else:
            fm["exact"] += 1
        if pd.notna(m["fthg"]):
            ok = (int(r.fthg), int(r.ftag)) == (int(m["fthg"]), int(m["ftag"]))
            sc["compared"] += 1
            sc["agree"] += ok
            agrees.append(ok)
            if not ok:
                sc["mismatches"].append(f"{label}: football-data {int(r.fthg)}-{int(r.ftag)}, "
                                        f"canonical {int(m['fthg'])}-{int(m['ftag'])}")
        else:
            agrees.append(None)
        if r.kickoff_time_local and m.get("kickoff_time_local"):
            kt["compared"] += 1
            if r.kickoff_time_local == m["kickoff_time_local"]:
                kt["agree"] += 1
            else:
                kt["differences"].append(f"{label}: football-data {r.kickoff_time_local}, "
                                         f"canonical {m['kickoff_time_local']}")
    df["fixture_id"] = fids
    df["canonical_date_offset_days"] = offs
    df["canonical_score_agrees"] = agrees
    for name, n in (("shifted", len(fm["shifted"])), ("unmatched", len(fm["unmatched"])),
                    ("score mismatches", len(sc["mismatches"]))):
        if n:
            rep["warnings"].append(f"{n} row(s) {name} against the canonical fixtures (see "
                                   "fixture_match / score_agreement)")
    rep["fixture_match"] = {**fm, "tolerance_days": DATE_TOLERANCE_DAYS}
    rep["score_agreement"] = sc
    rep["kickoff_time_agreement"] = kt


def coverage(df: pd.DataFrame) -> dict[str, float]:
    """Share of rows with a value, per research column."""
    return {c: round(float(df[c].notna().mean()), 4) for c in RESEARCH_COLUMNS} if len(df) else {}


# --- store ---------------------------------------------------------------------------------------
def store_path(data_dir: Path | str) -> Path:
    return Path(data_dir) / STORE_DIR / STORE_FILE


def load(data_dir: Path | str) -> pd.DataFrame:
    """All imported rows (empty frame with the documented columns when nothing was imported)."""
    p = store_path(data_dir)
    if not p.exists():
        df = pd.DataFrame(columns=COLUMNS)
    else:
        df = pd.read_csv(p, dtype={"kickoff_time_local": "string", "referee": "string",
                                   "fixture_id": "string", "home_team_id": "string",
                                   "away_team_id": "string", "ftr": "string"},
                         keep_default_na=True)
        df = df.reindex(columns=COLUMNS)
    for c in _DATETIME_COLS:
        df[c] = pd.to_datetime(df[c], utc=True, format="ISO8601")
    df["match_date"] = pd.to_datetime(df["match_date"], format="%Y-%m-%d")
    for c in ["row_number", "canonical_date_offset_days", "fthg", "ftag", "hthg", "htag",
              *STAT_FIELDS, *ODDS_FIELDS]:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    df["canonical_score_agrees"] = df["canonical_score_agrees"].astype("object")
    return df


def _iso(v) -> str:
    return pd.Timestamp(v).tz_convert("UTC").isoformat() if pd.notna(v) else ""


def _to_storage(df: pd.DataFrame) -> pd.DataFrame:
    """Plain strings for the time columns, so stored and new rows concatenate cleanly."""
    out = df.reindex(columns=COLUMNS).copy()
    for c in _DATETIME_COLS:
        out[c] = [_iso(v) for v in out[c]]
    out["match_date"] = [pd.Timestamp(v).strftime("%Y-%m-%d") for v in out["match_date"]]
    return out


def _save(df: pd.DataFrame, data_dir: Path | str) -> None:
    p = store_path(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".csv.tmp")
    df[COLUMNS].to_csv(tmp, index=False, encoding="utf-8", lineterminator="\n")
    os.replace(tmp, p)


def import_folder(folder: Path | str, data_dir: Path | str, tables: dict[str, list[dict]], *,
                  now: datetime, allow_other_divisions: bool = False) -> dict:
    """Validate and store every ``*.csv`` in ``folder``; return the validation report.

    ``tables`` are the canonical PL tables (``store.read_tables``): at least ``team``, and
    ``season``/``fixture``/``result`` for fixture and score matching. Files with errors are
    rejected whole; the others are stored. Nothing is downloaded.
    """
    folder = Path(folder)
    canon = Canonical(tables)
    existing = load(data_dir)
    have = set(existing["file_sha256"].dropna())
    report: dict = {"generated_at_utc": require_utc(now).isoformat(), "source": SOURCE,
                    "folder": str(folder), "store": str(store_path(data_dir)),
                    "restrictions": RESTRICTIONS, "files": []}
    paths = sorted(folder.glob("*.csv")) if folder.is_dir() else []
    if not folder.is_dir():
        report["errors"] = [f"folder not found: {folder}"]
    elif not paths:
        report["errors"] = [f"no *.csv files in {folder}"]
    new_frames = []
    for path in paths:
        raw_sha = hashlib.sha256(path.read_bytes()).hexdigest()
        if raw_sha in have:
            report["files"].append({"file": path.name, "sha256": raw_sha,
                                    "season": season_from_name(path.name),
                                    "status": "already_imported", "rows": int(
                                        (existing["file_sha256"] == raw_sha).sum()),
                                    "errors": [], "warnings": []})
            continue
        df, rep = parse_file(path, canon, now=now, allow_other_divisions=allow_other_divisions)
        if not rep["errors"]:
            rep["status"] = "imported"
            new_frames.append(df)
            have.add(raw_sha)
        report["files"].append(rep)

    superseded = []
    if new_frames:
        new = _to_storage(pd.concat(new_frames, ignore_index=True))
        for r in new[new.duplicated(KEY, keep="last")].itertuples(index=False):
            superseded.append(f"{r.match_date} {r.home_name} v {r.away_name}: {r.source_file} "
                              "superseded by a later file in this import")
        new = new.drop_duplicates(KEY, keep="last")
        old = _to_storage(existing)
        new_keys = set(map(tuple, new[KEY].to_numpy()))
        hit = np.array([tuple(k) in new_keys for k in old[KEY].to_numpy()], dtype=bool)
        for r in old[hit].itertuples(index=False):
            superseded.append(f"{r.match_date} {r.home_name} v {r.away_name}: {r.source_file} "
                              "superseded by a newer file")
        frames = [f for f in (old[~hit], new) if len(f)]
        merged = pd.concat(frames, ignore_index=True)
        _save(merged.sort_values(["match_date", "div", "home_name"]), data_dir)
    final = load(data_dir)
    report["superseded"] = superseded
    report["totals"] = {
        "files": len(report["files"]),
        "imported": sum(f["status"] == "imported" for f in report["files"]),
        "already_imported": sum(f["status"] == "already_imported" for f in report["files"]),
        "rejected": sum(f["status"] == "rejected" for f in report["files"]),
        "rows_added": int(sum(f["rows"] for f in report["files"] if f["status"] == "imported")),
        "rows_stored": len(final)}
    report["coverage_by_season"] = {s: {"rows": len(g), **coverage(g)}
                                    for s, g in final.groupby("season")}
    report["ok"] = not report.get("errors") and report["totals"]["rejected"] == 0
    return report


def write_report(report: dict, data_dir: Path | str) -> Path:
    p = Path(data_dir) / "reports" / REPORT_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    return p


# --- dashboard helper ----------------------------------------------------------------------------
_PAIRS = {"goals": ("fthg", "ftag"), "shots": ("home_shots", "away_shots"),
          "shots_on_target": ("home_shots_on_target", "away_shots_on_target"),
          "corners": ("home_corners", "away_corners"), "fouls": ("home_fouls", "away_fouls"),
          "yellow": ("home_yellow", "away_yellow"), "red": ("home_red", "away_red")}
RECENT_COLUMNS = ["match_date", "usable_from_utc", "venue", "opponent", "opponent_team_id",
                  *[f"{k}_{s}" for k in _PAIRS for s in ("for", "against")], "source_file"]


def team_recent_stats(df: pd.DataFrame, team_id: str, before_utc: datetime | pd.Timestamp,
                      n: int = 10) -> pd.DataFrame:
    """The team's last ``n`` matches whose row was usable strictly before ``before_utc``, from the
    team's perspective (``*_for`` / ``*_against``), most recent first."""
    t = pd.Timestamp(before_utc)
    if t.tzinfo is None:
        raise ValueError("before_utc must be timezone-aware")
    if df.empty:
        return pd.DataFrame(columns=RECENT_COLUMNS)
    ok = df[(df["usable_from_utc"] < t)
            & ((df["home_team_id"] == team_id) | (df["away_team_id"] == team_id))]
    ok = ok.sort_values("usable_from_utc", ascending=False).head(n)
    rows = []
    for r in ok.to_dict("records"):
        home = r["home_team_id"] == team_id
        rec = {"match_date": r["match_date"], "usable_from_utc": r["usable_from_utc"],
               "venue": "H" if home else "A",
               "opponent": r["away_name"] if home else r["home_name"],
               "opponent_team_id": r["away_team_id"] if home else r["home_team_id"],
               "source_file": r["source_file"]}
        for k, (h, a) in _PAIRS.items():
            rec[f"{k}_for"], rec[f"{k}_against"] = (r[h], r[a]) if home else (r[a], r[h])
        rows.append(rec)
    return pd.DataFrame(rows, columns=RECENT_COLUMNS)


# --- command line --------------------------------------------------------------------------------
def summary_lines(report: dict) -> list[str]:
    lines = []
    for f in report["files"]:
        lines.append(f"{f['status'].upper():17} {f['file']} season={f.get('season')} "
                     f"rows={f['rows']}")
        lines += [f"  ERROR {e}" for e in f["errors"][:20]]
        lines += [f"  warn  {w}" for w in f["warnings"][:10]]
    lines += [f"ERROR {e}" for e in report.get("errors", [])]
    t = report["totals"]
    lines.append(f"files {t['files']}: imported {t['imported']}, already imported "
                 f"{t['already_imported']}, rejected {t['rejected']}; rows added "
                 f"{t['rows_added']}, stored {t['rows_stored']}, superseded "
                 f"{len(report['superseded'])}")
    return lines


def cli_import(folder: Path | str, data_dir: Path | str, *,
               allow_other_divisions: bool = False) -> int:
    """What ``notadegen import-match-stats --dir <folder>`` runs. Exit code 1 if any file was
    rejected (the other files are still imported)."""
    from notadegen.store import DB_NAME, read_tables
    db = Path(data_dir) / DB_NAME
    if not db.exists():
        print(f"no database at {db}; run `notadegen ingest` first")
        return 2
    tables = read_tables(db, ("season", "team", "fixture", "result"))
    report = import_folder(folder, data_dir, tables, now=datetime.now(UTC),
                           allow_other_divisions=allow_other_divisions)
    path = write_report(report, data_dir)
    for line in summary_lines(report):
        print(line)
    print(f"report -> {path}")
    print("Research only: never commit these files or the store (data/ is git-ignored).")
    return 0 if report["ok"] else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dir", required=True, help="folder with personally downloaded CSVs")
    ap.add_argument("--data-dir", default=os.environ.get("NOTADEGEN_DATA_DIR") or "data")
    ap.add_argument("--allow-other-divisions", action="store_true")
    a = ap.parse_args(argv)
    return cli_import(Path(a.dir), Path(a.data_dir), allow_other_divisions=a.allow_other_divisions)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())


__all__ = ["COLUMNS", "RESEARCH_COLUMNS", "import_folder", "load", "team_recent_stats",
           "write_report", "cli_import", "season_from_name"]
