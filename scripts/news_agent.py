"""The news agent's side of its trial (docs/news_agent.md).

    due            list the matches that need an entry, as JSON
    check FILE     apply the same rules the public job applies
    submit FILE    check, then put the file on the `news-agent` branch for the public job to record
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from notadegen.evaluation.sequential import P_COLS
from notadegen.news_agent import INBOX_FILE, NEWS_FILE, check
from notadegen.news_agent import due as open_matches

BRANCH = "news-agent"


def git(*args: str, data: bytes | None = None) -> str:
    return subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE,
                          input=data).stdout.decode().strip()


def published(name: str) -> list[dict]:
    held = git("ls-tree", "--name-only", "FETCH_HEAD").split()
    return [json.loads(x) for x in git("show", f"FETCH_HEAD:{name}").splitlines()] \
        if name in held else []


def load_open(now: datetime) -> list[dict]:
    git("fetch", "--depth=1", "origin", "refs/heads/ledger")
    return open_matches(published("forecasts.jsonl"), published(NEWS_FILE), now)


def submit(text: bytes) -> str:
    """One commit on top of the branch. Not forced, so a concurrent update makes it fail."""
    ref = f"refs/heads/{BRANCH}"
    parent = []
    if git("ls-remote", "--heads", "origin", ref):
        git("fetch", "--depth=1", "origin", ref)
        parent = ["-p", git("rev-parse", "FETCH_HEAD")]
    blob = git("hash-object", "-w", "--stdin", data=text)
    tree = git("mktree", data=f"100644 blob {blob}\t{INBOX_FILE}\n".encode())
    commit = git("commit-tree", tree, *parent, "-m", "News agent proposal")
    git("push", "origin", f"{commit}:{ref}")
    return commit


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["due", "check", "submit"])
    ap.add_argument("file", type=Path, nargs="?")
    args = ap.parse_args(argv)
    now = datetime.now(UTC)
    matches = load_open(now)
    if args.command == "due":
        print(json.dumps([{
            "base_hash": r["record_hash"], "home": r["home"], "away": r["away"],
            "kickoff_utc": r["kickoff_utc"],
            "percent": [round(100 * r["markets"][k], 1) for k in P_COLS]} for r in matches],
            indent=1, ensure_ascii=False))
        return 0
    if args.file is None:
        ap.error("a file is needed")
    text = args.file.read_bytes()
    good, bad = check(json.loads(text), matches, now)
    for p in bad:
        print("PROBLEM", p)
    print(f"{len(good)} of {len(matches)} open matches pass")
    if bad or not good:
        return 1
    if args.command == "submit":
        print("submitted", submit(text)[:10])
    return 0


if __name__ == "__main__":
    sys.exit(main())
