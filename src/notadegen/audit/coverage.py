"""Field-level availability profiling for football-data.co.uk style CSVs.

``profile_csv`` reports, for one season file, the share of rows in which each column is
non-empty. ``season_matrix`` combines several seasons into one column-by-season matrix, so
claims such as "closing odds exist from 2019/20" are checked against the files themselves.
"""

from __future__ import annotations

import csv
import io

# Column groups of interest, from football-data.co.uk notes.txt. Not exhaustive: the matrix
# reports every column actually present.
KEY_GROUPS: dict[str, tuple[str, ...]] = {
    "results": ("Date", "Time", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR", "HTHG", "HTAG"),
    "match_stats": ("Referee", "HS", "AS", "HST", "AST", "HC", "AC", "HF", "AF", "HY", "AY",
                    "HR", "AR"),
    "odds_1x2_pre_closing": ("B365H", "PSH", "MaxH", "AvgH"),
    "odds_1x2_closing": ("B365CH", "PSCH", "MaxCH", "AvgCH"),
    "odds_totals": ("B365>2.5", "P>2.5", "Max>2.5", "Avg>2.5", "B365C>2.5", "PC>2.5"),
    "odds_asian_handicap": ("AHh", "B365AHH", "PAHH", "AHCh", "PCAHH"),
}


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("cannot decode CSV")  # pragma: no cover - latin-1 decodes any bytes


def profile_csv(raw: bytes) -> tuple[int, dict[str, float]]:
    """Return (row count, {column: non-empty share}). Trailing empty rows are ignored."""
    reader = csv.reader(io.StringIO(_decode(raw)))
    header = [h.strip() for h in next(reader)]
    rows = [r for r in reader if any(cell.strip() for cell in r)]
    n = len(rows)
    shares = {}
    for j, col in enumerate(header):
        if not col:
            continue
        filled = sum(1 for r in rows if j < len(r) and r[j].strip() != "")
        shares[col] = filled / n if n else 0.0
    return n, shares


def season_matrix(profiles: dict[str, tuple[int, dict[str, float]]]) -> list[dict]:
    """Rows of {column, group, <season>: share or None when the column is absent}."""
    seasons = sorted(profiles)
    columns = sorted({c for _, shares in profiles.values() for c in shares})
    group_of = {c: g for g, cols in KEY_GROUPS.items() for c in cols}
    out = []
    for col in columns:
        row = {"column": col, "group": group_of.get(col, "other")}
        for s in seasons:
            row[s] = profiles[s][1].get(col)
        out.append(row)
    return out


def matrix_markdown(profiles: dict[str, tuple[int, dict[str, float]]],
                    groups_only: bool = True) -> str:
    seasons = sorted(profiles)
    rows = season_matrix(profiles)
    if groups_only:
        rows = [r for r in rows if r["group"] != "other"]
    head = "| Column | Group | " + " | ".join(seasons) + " |"
    sep = "| --- | --- | " + " | ".join("---" for _ in seasons) + " |"
    lines = [head, sep, "| rows | | " + " | ".join(str(profiles[s][0]) for s in seasons) + " |"]
    for r in sorted(rows, key=lambda r: (r["group"], r["column"])):
        cells = ["absent" if r[s] is None else f"{r[s]:.0%}" for s in seasons]
        lines.append(f"| {r['column']} | {r['group']} | " + " | ".join(cells) + " |")
    return "\n".join(lines)
