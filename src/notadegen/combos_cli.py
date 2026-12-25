"""``notadegen combos``: slate, prices, price, check and evidence (docs/combos.md)."""

from __future__ import annotations

import json
import urllib.request
from collections import Counter
from datetime import timedelta
from pathlib import Path

import pandas as pd

from notadegen.combos import build_report, check_report
from notadegen.ingest import kalshi
from notadegen.research import EvidenceStore
from notadegen.timeutil import utc_now

PUBLIC = "https://raw.githubusercontent.com/Sherap24/NotADegen/ledger/"
LEGS = ("home", "draw", "away", "over_1.5", "over_2.5", "over_3.5", "btts_yes")


def _public(name: str) -> dict:
    with urllib.request.urlopen(PUBLIC + name, timeout=60) as resp:  # noqa: S310 - fixed host
        return json.load(resp)


def blank_slate(fixtures: dict, upcoming: dict, days: float, now) -> dict:
    """Coming matches with our published forecast and empty prices to fill in."""
    p = {(m["home"], m["away"], m["kickoff_utc"]): m["p"] for m in upcoming["matches"]}
    end = pd.Timestamp(now + timedelta(days=days))
    matches = []
    for m in fixtures["matches"]:
        if pd.Timestamp(now) < pd.Timestamp(m["kickoff_utc"]) <= end:
            matches.append({
                "id": f"{m['home']} v {m['away']}", "home": m["home"], "away": m["away"],
                "kickoff_utc": m["kickoff_utc"], "goals": m["goals"],
                "p_1x2": p.get((m["home"], m["away"], m["kickoff_utc"])),
                "priced_at_utc": None,
                "prices": {leg: {"bid": None, "ask": None} for leg in LEGS}})
    return {"forecast_made_at_utc": fixtures["made_at_utc"], "matches": matches, "combos": []}


def _pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def _name(legs: list[dict]) -> str:
    by_match: dict[str, list[str]] = {}
    for x in legs:
        by_match.setdefault(x["match"], []).append(x["leg"].replace("_", " "))
    return "; ".join(f"{match}: {' + '.join(names)}" for match, names in by_match.items())


def shortlist(look_up: list[dict], per_match: int = 2, least: float = 0.10) -> list[dict]:
    """The strongest links of each match, without long shots."""
    seen: Counter = Counter()
    out = []
    for r in look_up:
        match = r["legs"][0]["match"]
        if r["anchored"] >= least and seen[match] < per_match:
            seen[match] += 1
            out.append(r)
    return out


def markdown(report: dict) -> str:
    lines = [f"Made {report['made_at_utc']}. Chances use Kalshi's own leg prices; the model column "
             "is our forecast alone.", ""]
    if report["combos"]:
        lines += ["| Combo | Verdict | Price + fee | Chance | Cautious chance | Our model |",
                  "| --- | --- | --- | --- | --- | --- |"]
        for r in report["combos"]:
            cost = f"{100 * r['cost']:.1f}c" if "cost" in r else "no quote"
            lines.append(f"| {_name(r['legs'])} | {r['verdict']} | {cost} | {_pct(r['anchored'])} "
                         f"| {_pct(r['cautious'])} | {_pct(r['model'])} |")
        lines.append("")
    if report["look_up"]:
        lines += ["Same-match pairs to look up, strongest link first. Long shots under 10% and "
                  "further pairs are in the report file.", "",
                  "| Pair | Chance | If legs were unrelated | Pay at most |",
                  "| --- | --- | --- | --- |"]
        lines += [f"| {_name(r['legs'])} | {_pct(r['anchored'])} | {_pct(r['legs_multiplied'])} | "
                  f"{100 * r['highest_price']:.0f}c |" for r in shortlist(report["look_up"])]
        lines.append("")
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
        missing = kalshi.fill(slate, kalshi.leg_prices(), now.isoformat())
        slate_path.write_text(json.dumps(slate, indent=1) + "\n", encoding="utf-8")
        for m in slate["matches"]:
            print(f"{m['id']}: {len(m['prices'])} prices")
        return 1 if missing and len(missing) == len(slate["matches"]) else 0
    report_path = slate_path.with_name(slate_path.stem + "_report.json")
    if args.step == "price":
        report = build_report(slate, now)
        report_path.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
        print(markdown(report))
        print(f"\n{report_path}")
        return 0
    if args.step == "check":
        problems = check_report(slate, json.loads(report_path.read_text(encoding="utf-8")))
        print("\n".join(problems) or "check passed: simulation, fees and verdicts agree")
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
    s = step.add_parser("slate", help="coming matches with our forecast and empty prices")
    s.add_argument("--days", type=float, default=3)
    s.add_argument("--out", default=None)
    for name, text in (("prices", "fill in Kalshi's public single-leg prices (read-only)"),
                       ("price", "price and rank the combos in a filled-in slate"),
                       ("check", "replay a report by simulation"),
                       ("evidence", "team news on file for each match")):
        step.add_parser(name, help=text).add_argument("--slate", required=True)
    p.set_defaults(func=cmd_combos)


