"""``notadegen combos``: slate, prices, price, check and evidence (docs/combos.md)."""

from __future__ import annotations

import json
import urllib.request
from collections import Counter
from datetime import timedelta
from pathlib import Path

import pandas as pd

from notadegen import bookmaker_lines
from notadegen.combos import build_report, check_report
from notadegen.ingest.football_data_org import ApiError, CredentialsMissing
from notadegen.prices import connect
from notadegen.research import EvidenceStore
from notadegen.timeutil import utc_now

LEAGUE = "soccer_epl"
PUBLIC = "https://raw.githubusercontent.com/Sherap24/NotADegen/ledger/"


def _public(name: str) -> dict:
    with urllib.request.urlopen(PUBLIC + name, timeout=60) as resp:  # noqa: S310 - fixed host
        return json.load(resp)


def blank_slate(fixtures: dict, upcoming: dict, days: float, now) -> dict:
    """Coming matches with our published forecast, ready for the bookmakers' chances."""
    p = {(m["home"], m["away"], m["kickoff_utc"]): m["p"] for m in upcoming["matches"]}
    end = pd.Timestamp(now + timedelta(days=days))
    matches = []
    for m in fixtures["matches"]:
        if pd.Timestamp(now) < pd.Timestamp(m["kickoff_utc"]) <= end:
            matches.append({
                "id": f"{m['home']} v {m['away']}", "home": m["home"], "away": m["away"],
                "kickoff_utc": m["kickoff_utc"], "goals": m["goals"],
                "p_1x2": p.get((m["home"], m["away"], m["kickoff_utc"])),
                "priced_at_utc": None, "prices": {}})
    return {"forecast_made_at_utc": fixtures["made_at_utc"], "matches": matches, "combos": []}


def _pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def _name(legs: list[dict]) -> str:
    by_match: dict[str, list[str]] = {}
    for x in legs:
        by_match.setdefault(x["match"], []).append(x["leg"].replace("_", " "))
    return "; ".join(f"{match}: {' + '.join(names)}" for match, names in by_match.items())


def shortlist(pairs: list[dict], per_match: int = 2, least: float = 0.10) -> list[dict]:
    """The strongest links of each match, without long shots."""
    seen: Counter = Counter()
    out = []
    for r in pairs:
        match = r["legs"][0]["match"]
        if r["chance"] >= least and seen[match] < per_match:
            seen[match] += 1
            out.append(r)
    return out


def _table(rows: list[dict]) -> list[str]:
    return ["| Combo | Pay at most | Chance | If legs were unrelated | Our model |",
            "| --- | --- | --- | --- | --- |",
            *(f"| {_name(r['legs'])} | {100 * r['highest_price']:.0f}c | {_pct(r['chance'])} | "
              f"{_pct(r['legs_multiplied'])} | {_pct(r['model'])} |" for r in rows), ""]


def markdown(report: dict) -> str:
    lines = [f"Made {report['made_at_utc']}. Chances come from bookmakers; the last column is our "
             "forecast alone. Estimates, with no proven edge.", ""]
    if report["combos"]:
        lines += ["Combos asked for:", "", *_table(report["combos"])]
    if report["pairs"]:
        lines += ["Same-match pairs, strongest link between the legs first. This is not an order "
                  "of value. Long shots under 10% are left out.", "",
                  *_table(shortlist(report["pairs"]))]
    lines += [f"- Not priced: {a['reason']}" for a in report["abstained"]]
    lines += [f"- Skipped {k}: {why}" for k, why in report["skipped_matches"].items()]
    return "\n".join(lines)


def cmd_combos(args) -> int:
    from notadegen.cli import data_dir

    folder = data_dir(args) / "combos"
    now = utc_now()
    if args.step == "slate":
        slate = blank_slate(_public("fixtures.json"), _public("upcoming.json"), args.days, now)
        out = Path(args.out or folder / f"slate_{now:%Y%m%dT%H%M}.json")
        if out.exists():
            print(f"{out} exists, not overwritten")
            return 1
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(slate, indent=1) + "\n", encoding="utf-8")
        print(f"{len(slate['matches'])} matches: {out}")
        return 0
    slate_path = Path(args.slate)
    slate = json.loads(slate_path.read_text(encoding="utf-8"))
    if args.step == "prices":
        try:
            api = connect()
            missing = bookmaker_lines.fill(slate, bookmaker_lines.fetch(api, LEAGUE, now))
        except (CredentialsMissing, ApiError) as exc:
            print(exc)
            return 1
        slate_path.write_text(json.dumps(slate, indent=1) + "\n", encoding="utf-8")
        for m in slate["matches"]:
            print(f"{m['id']}: {', '.join(m['prices']) or 'nothing usable'}")
        print(f"{api.credits_left} credits left this month")
        return 1 if len(missing) == len(slate["matches"]) else 0
    report_path = slate_path.with_name(slate_path.stem + "_report.json")
    if args.step == "price":
        report = build_report(slate, now)
        report_path.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
        print(markdown(report))
        print(f"\n{report_path}")
        return 0
    if args.step == "check":
        problems = check_report(slate, json.loads(report_path.read_text(encoding="utf-8")))
        print("\n".join(problems) or "check passed: simulation and highest prices agree")
        return 1 if problems else 0
    store = EvidenceStore(data_dir(args) / "research" / "evidence.jsonl")
    for m in slate["matches"]:
        found = store.for_fixture(m["home"], m["away"], m["kickoff_utc"][:10])
        print(f"## {m['id']}")
        if found.empty:
            print("no team news on file")
        for x in found.to_dict("records"):
            print(f"- [{x['status']}] {x['team']}: {x['claim']} ({x['source_name']}, published "
                  f"{x['published_at_utc'] or 'unknown'}) {x['source_url']}")
    return 0


def add_parser(sub) -> None:
    p = sub.add_parser("combos", help="price combinations of soccer contracts (docs/combos.md)")
    step = p.add_subparsers(dest="step", required=True)
    s = step.add_parser("slate", help="coming matches with our forecast")
    s.add_argument("--days", type=float, default=3)
    s.add_argument("--out", default=None)
    for name, text in (("prices", "fill in bookmakers' chances (2 credits of The Odds API)"),
                       ("price", "chance and highest price of each combo"),
                       ("check", "replay a report by simulation"),
                       ("evidence", "team news on file for each match")):
        step.add_parser(name, help=text).add_argument("--slate", required=True)
    p.set_defaults(func=cmd_combos)


