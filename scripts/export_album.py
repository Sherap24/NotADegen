"""Write site/data.js: the matches behind the sticker-album page (site/index.html).

October sheet: retrospective Dixon-Coles v1 forecasts from the local CC0 build (run
``uv run notadegen ingest`` first). December sheet: the ten live forecasts exactly as published
in docs/research/forecast_review_2026-12.md, section 1. Changes no model, config or ledger.

Usage: ``uv run python scripts/export_album.py``
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import dashboard_data as dd  # noqa: E402

LEAD = "Coventry City"  # the opening sticker: a match the model got wrong
SHORT = {"Leeds United": "Leeds", "Brighton & Hove Albion": "Brighton", "Ipswich Town": "Ipswich",
         "Manchester United": "Man United", "Tottenham Hotspur": "Tottenham",
         "Nottingham Forest": "Nott'm Forest", "Nottm Forest": "Nott'm Forest",
         "Hull City": "Hull", "Manchester City": "Man City", "Coventry City": "Coventry",
         "Newcastle United": "Newcastle"}


def short(name: str) -> str:
    return SHORT.get(name, name)


def retrospective(n: int = 10) -> list[dict]:
    df = dd.build_frame(dd.load_tables(dd.db_path()))
    configs = [m for m in dd.load_models_config()[0] if dd.model_name(m) == "dixon_coles"]
    fixtures = dd.played_fixtures(df, "2026/27").sort_values("kickoff_utc").tail(n)
    fits, out = {}, []
    for fid in fixtures["fixture_id"]:
        ctx = dd.retro_context(df, fid)
        if ctx.anchor not in fits:
            fits[ctx.anchor] = dd.fit_models(ctx.train, ctx.anchor, configs)
        table, grids, _ = dd.forecast(fits[ctx.anchor], ctx.fixture)
        row, probs = ctx.fixture.iloc[0], table.iloc[0]
        grid = np.asarray(grids["dixon_coles"])
        capped = np.zeros((7, 7))  # the last row and column hold "6 or more"
        for (h, a), p in np.ndenumerate(grid):
            capped[min(h, 6), min(a, 6)] += p
        score = re.search(r" (\d+)-(\d+) ", dd.actual_result(ctx.fixture))
        out.append({"h": short(row["home"]), "a": short(row["away"]),
                    "d": str(row["kickoff_utc"])[:10], "s": [int(g) for g in score.groups()],
                    "p": [round(float(probs[c]) * 100, 1)
                          for c in ("P(home)", "P(draw)", "P(away)")],
                    "thin": [short(t["team"]) for t in dd.limitations(ctx)["thin"]],
                    "g": [[round(float(v), 5) for v in line] for line in capped]})
    return sorted(out, key=lambda m: m["h"] != short(LEAD))


def live() -> list[dict]:
    text = (ROOT / "docs/research/forecast_review_2026-12.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| (.+?) v (.+?) \| (\d+)-(\d+) \| ([\d.]+) / ([\d.]+) / ([\d.]+) \|",
                      text, re.M)
    if len(rows) != 10:
        raise SystemExit(f"expected 10 live matches in the review, found {len(rows)}")
    return [{"h": short(h), "a": short(a), "d": "12–14 Dec 2026", "s": [int(x), int(y)],
             "p": [round(float(p) * 100) for p in ps]} for h, a, x, y, *ps in rows]


def main() -> None:
    sheets = [
        {"id": "oct26", "name": "October look-back",
         "note": "Ten matches, 10–12 October 2026. The forecasts were worked out later, using "
                 "only results known 24 hours before kickoff.", "m": retrospective()},
        {"id": "dec26", "name": "December, recorded live",
         "note": "Ten matches, 12–14 December 2026. These forecasts were saved before kickoff, "
                 "about 24 hours ahead.", "m": live()}]
    body = json.dumps(sheets, ensure_ascii=False, separators=(",", ":"))
    head = ("// Written by scripts/export_album.py. Dixon-Coles v1. g = score grid, last row and "
            "column 6+.\n")
    (ROOT / "site/data.js").write_text(f"{head}const SHEETS = {body};\n", encoding="utf-8")


if __name__ == "__main__":
    main()
