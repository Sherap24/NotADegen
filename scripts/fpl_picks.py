"""Check and publish the daily FPL picks (docs/fpl_picks.md).

    check FILE     refuse picks without a source, a known club or a plausible date
    publish FILE   check, then add the file as one commit on the `fpl-picks` branch
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

BRANCH = "fpl-picks"
NAME = "picks.json"
LISTS = {"buy": 12, "captain": 4, "sell": 8, "wait": 8, "news": 15}  # most entries allowed
POSITIONS = {"GK", "DEF", "MID", "FWD"}
MAX_TEXT = 240
MAX_SOURCE_AGE = timedelta(days=4)


def _time(value) -> datetime | None:
    try:
        at = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo else None


def problems(doc: dict, clubs: set[str], now: datetime) -> list[str]:
    """Everything wrong with a picks file. ``clubs`` holds this season's club names."""
    out = []
    checked, deadline = _time(doc.get("checked_at_utc")), _time(doc.get("deadline_utc"))
    if checked is None or not now - timedelta(hours=12) <= checked <= now:
        out.append("checked_at_utc must be within the last 12 hours")
    if deadline is None or not now < deadline <= now + timedelta(days=30):
        out.append("deadline_utc must be the next deadline")
    if type(doc.get("gameweek")) is not int or not 1 <= doc["gameweek"] <= 38:
        out.append("gameweek must be 1 to 38")
    sources = doc.get("sources") or []
    if not sources:
        out.append("no sources")
    for i, s in enumerate(sources):
        if not re.fullmatch(r"https://[^\s\"'<>]+", str(s.get("url"))) or not s.get("title"):
            out.append(f"source {i}: needs a title and an https link")
        day = _time(f"{s.get('date')}T00:00:00+00:00")
        if day is None or not now - MAX_SOURCE_AGE <= day <= now:
            out.append(f"source {i}: the date is missing, too old or in the future")
    for part, most in LISTS.items():
        rows = doc.get(part)
        if not isinstance(rows, list) or len(rows) > most or (part == "buy" and not rows):
            out.append(f"{part}: needs a list of at most {most}")
            continue
        for r in rows:
            label = f"{part}: {r.get('name')}"
            if not r.get("name") or r.get("club") not in clubs:
                out.append(f"{label}: unknown club {r.get('club')}")
            if not r.get("why") or any(len(str(r.get(k) or "")) > MAX_TEXT
                                       for k in ("name", "why", "risk")):
                out.append(f"{label}: needs a reason, and no text over {MAX_TEXT} characters")
            if not r.get("sources") or any(type(i) is not int or not 0 <= i < len(sources)
                                           for i in r["sources"]):
                out.append(f"{label}: needs a source from the list")
            if part == "buy":
                if r.get("position") not in POSITIONS:
                    out.append(f"{label}: position must be one of {sorted(POSITIONS)}")
                price = r.get("price")  # null when no report gives it
                if price is not None and not (isinstance(price, float) and 3.5 <= price <= 20):
                    out.append(f"{label}: implausible price {price}")
    # The same player cannot be both a buy and a sell.
    named = [{(r.get("name"), r.get("club")) for r in doc.get(k) or []}
             for k in ("buy", "sell", "wait")]
    if clash := (named[0] & (named[1] | named[2])) | (named[1] & named[2]):
        out.append(f"in two lists: {', '.join(sorted(n for n, _ in clash))}")
    return out


def git(*args: str, data: bytes | None = None) -> str:
    return subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE,
                          input=data).stdout.decode().strip()


def season_clubs() -> set[str]:
    """Club names from the public ledger, which uses the names the page shows."""
    git("fetch", "--depth=1", "origin", "refs/heads/ledger")
    last = git("show", "FETCH_HEAD:season.jsonl").splitlines()[-1]
    return {c["club"] for c in json.loads(last)["clubs"]}


def publish(text: bytes, message: str) -> str:
    """One commit on top of the branch. Not forced, so a concurrent update makes it fail."""
    ref = f"refs/heads/{BRANCH}"
    found = subprocess.run(["git", "ls-remote", "--exit-code", "--heads", "origin", ref],
                           stdout=subprocess.PIPE)
    if found.returncode not in (0, 2):  # 2 means "no such branch"
        raise SystemExit("could not read the picks branch; stopping")
    parent = []
    if found.returncode == 0:
        git("fetch", "--depth=1", "origin", ref)
        parent = ["-p", git("rev-parse", "FETCH_HEAD")]
    blob = git("hash-object", "-w", "--stdin", data=text)
    tree = git("mktree", data=f"100644 blob {blob}\t{NAME}\n".encode())
    commit = git("commit-tree", tree, *parent, "-m", message)
    git("push", "origin", f"{commit}:{ref}")
    return commit


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["check", "publish"])
    ap.add_argument("file", type=Path)
    args = ap.parse_args()
    doc = json.loads(args.file.read_text(encoding="utf-8"))
    if found := problems(doc, season_clubs(), datetime.now(UTC)):
        raise SystemExit("\n".join(found))
    print("picks are valid")
    if args.command == "publish":
        text = (json.dumps(doc, indent=1, ensure_ascii=False) + "\n").encode()
        print("published", publish(text, f"FPL picks for gameweek {doc['gameweek']}")[:10])


if __name__ == "__main__":
    main()
