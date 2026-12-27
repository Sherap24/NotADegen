"""Publish, watch and check the public forecast ledger (docs/public_ledger.md).

    pull     copy the published files into a folder (GitHub Actions)
    publish  add the new files as one commit made and signed by GitHub (GitHub Actions)
    watch    open an issue if runs stop or a window is missed, close it when healthy (Actions)
    verify   check the public record; needs only git and an internet connection
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

from notadegen.ledger import Ledger
from notadegen.news_agent import INBOX_FILE, MAX_BYTES, NEWS_FILE, read_record
from notadegen.public import (
    APPEND_ONLY,
    LEDGER_FILE,
    PUBLISHED,
    SEASON_FILE,
    check_publication,
)

REPO = "Sherap24/NotADegen"
BRANCH = "ledger"
NEWS_BRANCH = "news-agent"  # the agent's proposals (docs/news_agent.md)
WORKFLOW = "public-forecasts.yml"
PARENT_FILE = ".parent"  # commit the files were read from; empty for a new branch
MAX_SILENCE = timedelta(hours=4)
MISS_LOOKBACK = timedelta(hours=24)
MAX_SEASON_AGE = timedelta(hours=36)
MAX_UPLOAD_DELAY = timedelta(hours=1)
ISSUE_TITLE = "Public forecasts need attention"


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE).stdout


def gh(method: str, path: str, body: dict | None = None):
    cmd = ["gh", "api", "-X", method, path]
    if body is not None:
        cmd += ["--input", "-"]
    out = subprocess.run(cmd, check=True, stdout=subprocess.PIPE,
                         input=json.dumps(body).encode() if body is not None else None).stdout
    return json.loads(out) if out.strip() else None


# --- pull / publish -------------------------------------------------------------------------------
def pull(out: Path, remote: str = "origin") -> str:
    out.mkdir(parents=True, exist_ok=True)
    # Exit code 2 means "no such branch". Anything else must stop the run: treating a network
    # error as a missing branch would start a second ledger.
    found = subprocess.run(["git", "ls-remote", "--exit-code", "--heads", remote,
                            f"refs/heads/{BRANCH}"], stdout=subprocess.PIPE)
    if found.returncode == 2:
        parent = ""
    elif found.returncode:
        raise SystemExit("could not read the ledger branch; stopping")
    else:
        git("fetch", "--depth=1", remote, f"refs/heads/{BRANCH}")
        parent = git("rev-parse", "FETCH_HEAD").decode().strip()
        for name in git("ls-tree", "--name-only", parent).decode().split():
            if name in PUBLISHED:
                (out / name).write_bytes(git("show", f"{parent}:{name}"))
        if not (out / LEDGER_FILE).exists():
            raise SystemExit("the ledger branch has no ledger file; stopping")
    (out / PARENT_FILE).write_text(parent, encoding="utf-8")
    pull_proposal(out, remote)
    return parent


def pull_proposal(out: Path, remote: str) -> None:
    """The news agent's latest proposal, if there is one. No fault in it may stop the forecasts."""
    (out / INBOX_FILE).unlink(missing_ok=True)
    try:
        ref = f"refs/heads/{NEWS_BRANCH}"
        if not git("ls-remote", "--heads", remote, ref).strip():
            return
        git("fetch", "--depth=1", remote, ref)
        if int(git("cat-file", "-s", f"FETCH_HEAD:{INBOX_FILE}")) <= MAX_BYTES:
            (out / INBOX_FILE).write_bytes(git("show", f"FETCH_HEAD:{INBOX_FILE}"))
    except (subprocess.CalledProcessError, ValueError) as exc:
        print(f"no news agent proposal read: {exc}")


def new_records(old: bytes, new: bytes) -> list[dict]:
    if not new.startswith(old) or (old and not old.endswith(b"\n")):
        raise SystemExit("the new file does not extend the published one; refusing to publish")
    return [json.loads(line) for line in new[len(old):].splitlines()]


def publish(out: Path, repo: str, *, api=gh, now: datetime | None = None) -> str | None:
    parent = (out / PARENT_FILE).read_text(encoding="utf-8").strip()
    files = {n: (out / n).read_bytes() for n in PUBLISHED if (out / n).exists()}
    if not files.get(LEDGER_FILE):
        print("no forecast recorded yet; nothing to publish")
        return None
    old = {}
    if parent:
        held = git("ls-tree", "--name-only", parent).decode().split()
        old = {n: git("show", f"{parent}:{n}") for n in PUBLISHED if n in held}
        if gone := sorted(old.keys() - files.keys()):
            raise SystemExit(f"this run is missing published files: {', '.join(gone)}")
    grown = {n: new_records(old.get(n, b""), files.get(n, b"")) for n in APPEND_ONLY}
    added = grown[LEDGER_FILE]
    changed = [n for n in files if files[n] != old.get(n)]
    if not changed:
        print("nothing changed")
        return None
    now = now or datetime.now(UTC)
    late = [r for r in [*added, *grown[NEWS_FILE]]
            if datetime.fromisoformat(r["kickoff_utc"]) <= now]
    if late:
        raise SystemExit(f"{len(late)} new records are past kickoff; publishing none of this run")
    tree = []
    for name in files:
        blob = api("POST", f"repos/{repo}/git/blobs",
                   {"content": base64.b64encode(files[name]).decode(), "encoding": "base64"})
        tree.append({"path": name, "mode": "100644", "type": "blob", "sha": blob["sha"]})
    made = api("POST", f"repos/{repo}/git/trees", {"tree": tree})
    message = (f"Record {len(added)} forecasts" if added else "Update scores and coverage")
    # No author, committer or date is given, so GitHub signs and dates the commit itself.
    commit = api("POST", f"repos/{repo}/git/commits",
                 {"message": message, "tree": made["sha"], "parents": [parent] if parent else []})
    if not commit["verification"]["verified"]:
        raise SystemExit("GitHub did not sign the commit; the branch was not updated")
    if parent:
        api("PATCH", f"repos/{repo}/git/refs/heads/{BRANCH}",
            {"sha": commit["sha"], "force": False})
    else:
        api("POST", f"repos/{repo}/git/refs", {"ref": f"refs/heads/{BRANCH}",
                                               "sha": commit["sha"]})
    print(f"published {commit['sha'][:10]}: {message}; changed {', '.join(changed)}")
    return commit["sha"]


# --- watch ----------------------------------------------------------------------------------------
def problems(last_success: datetime | None, coverage: dict, season_at: datetime | None,
             now: datetime) -> list[str]:
    out = []
    if last_success is None:
        out.append("No forecast run has succeeded.")
    elif now - last_success > MAX_SILENCE:
        out.append(f"The last successful run started at {last_success:%Y-%m-%d %H:%M} UTC.")
    if season_at is None or now - season_at > MAX_SEASON_AGE:
        out.append("The season chances have not been updated for over a day.")
    for w in coverage.get("windows", []):
        closed = datetime.fromisoformat(w["closed_at_utc"])
        if w["state"] == "missed" and now - closed <= MISS_LOOKBACK:
            out.append(f"Missed the {w['horizon']} window for {w['home']} v {w['away']}.")
    return out


def watch(out: Path, repo: str, *, api=gh, now: datetime | None = None) -> list[str]:
    now = now or datetime.now(UTC)
    runs = api("GET", f"repos/{repo}/actions/workflows/{WORKFLOW}/runs"
                      "?status=success&branch=main&per_page=1")["workflow_runs"]
    last = datetime.fromisoformat(runs[0]["run_started_at"]) if runs else None
    cover = json.loads((out / "coverage.json").read_text(encoding="utf-8"))
    days = (out / SEASON_FILE).read_text(encoding="utf-8").splitlines() \
        if (out / SEASON_FILE).exists() else []
    season_at = datetime.fromisoformat(json.loads(days[-1])["made_at_utc"]) if days else None
    found = problems(last, cover, season_at, now)
    issues = api("GET", f"repos/{repo}/issues?state=open&per_page=100"
                        "&creator=github-actions%5Bbot%5D")
    open_issue = next((i["number"] for i in issues if i["title"] == ISSUE_TITLE), None)
    if found and open_issue is None:
        body = "\n".join(["Found by the automatic check:", "", *(f"- {p}" for p in found), "",
                          f"See the [runs](https://github.com/{repo}/actions/workflows/{WORKFLOW}) "
                          "and `docs/public_ledger.md`. This issue closes itself once runs are "
                          "healthy and no window was missed in the past day."])
        api("POST", f"repos/{repo}/issues",
            {"title": ISSUE_TITLE, "body": body, "assignees": [repo.split("/")[0]]})
    elif not found and open_issue is not None:
        api("PATCH", f"repos/{repo}/issues/{open_issue}", {"state": "closed"})
    print("\n".join(found) or "healthy")
    return found


# --- verify ---------------------------------------------------------------------------------------
def line_commits(ref: str, name: str = LEDGER_FILE) -> list[str]:
    """The commit that added each line of a file, oldest first. Any removed line is refused."""
    log = git("log", "--reverse", "--first-parent", "-p", "-U0", "--no-color", "--no-ext-diff",
              "--format=commit %H", ref, "--", name)
    out, sha, in_hunk = [], "", False
    for line in log.split(b"\n"):
        if line.startswith(b"commit "):
            sha, in_hunk = line[7:].decode(), False
        elif line.startswith(b"@@"):
            in_hunk = True
        elif in_hunk and line.startswith(b"-"):
            raise SystemExit(f"commit {sha[:10]} removed or changed a published record")
        elif in_hunk and line.startswith(b"+"):
            out.append(sha)
    return out


def github_times(repo: str) -> dict[str, datetime | None]:
    """When GitHub verified its own signature on each commit of the branch."""
    out: dict[str, datetime | None] = {}
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "notadegen-verify"}
    if token := os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    page = 1
    while True:
        url = (f"https://api.github.com/repos/{repo}/commits"
               f"?sha={BRANCH}&per_page=100&page={page}")
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers),  # noqa: S310
                                    timeout=60) as resp:
            commits = json.load(resp)
        for c in commits:
            v = c["commit"]["verification"]
            # verified_at is set by GitHub on receipt, so nobody pushing a commit can backdate it
            at = v.get("verified_at") if v["verified"] else None
            out[c["sha"]] = datetime.fromisoformat(at) if at else None
        if len(commits) < 100:
            return out
        page += 1


def fetch_history(remote: str) -> str:
    """The branch with its whole history; a shallow copy would hide when records were added."""
    shallow = git("rev-parse", "--is-shallow-repository").strip() == b"true"
    git("fetch", *(["--unshallow"] if shallow else []), remote, f"refs/heads/{BRANCH}")
    return git("rev-parse", "FETCH_HEAD").decode().strip()


def check_season(lines: list[str], line_commit: list[str],
                 commit_time: dict[str, datetime | None]) -> list[str]:
    """Each day's season chances must have been published soon after they say they were made."""
    if len(lines) != len(line_commit):
        return [f"{len(lines)} season lines but {len(line_commit)} published lines"]
    out = []
    for line, sha in zip(lines, line_commit, strict=True):
        made, at = datetime.fromisoformat(json.loads(line)["made_at_utc"]), commit_time.get(sha)
        if at is None or not timedelta(0) <= at - made <= MAX_UPLOAD_DELAY:
            out.append(f"season chances of {made:%Y-%m-%d}: published {at or 'unsigned'}")
    return out


def verify(repo: str, work: Path) -> int:
    ref = fetch_history(f"https://github.com/{repo}.git")
    work.mkdir(parents=True, exist_ok=True)
    path = work / LEDGER_FILE
    path.write_bytes(git("show", f"{ref}:{LEDGER_FILE}"))
    led = Ledger(path)
    ok, message, head = led.verify()
    if not ok:
        print(f"FAILED: {message}")
        return 1
    times = github_times(repo)
    found = check_publication(led.records(), line_commits(ref), times)
    held = git("ls-tree", "--name-only", ref).decode().split()
    if NEWS_FILE in held:
        news = work / NEWS_FILE
        news.write_bytes(git("show", f"{ref}:{NEWS_FILE}"))
        entries = read_record(news)
        found += check_publication(entries, line_commits(ref, NEWS_FILE), times)
        print(f"{len(entries)} news agent entries")
    if SEASON_FILE in held:
        days = git("show", f"{ref}:{SEASON_FILE}").decode().splitlines()
        found += check_season(days, line_commits(ref, SEASON_FILE), times)
        print(f"{len(days)} days of season chances")
    for p in found[:50]:
        print("PROBLEM", p)
    print(f"{len(led.records())} records, chain ok, head {head[:16]}; "
          + (f"{len(found)} problems" if found else "all published before kickoff"))
    return 1 if found else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["pull", "publish", "watch", "verify"])
    ap.add_argument("--dir", type=Path, default=Path("build/public_ledger"))
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", REPO))
    args = ap.parse_args(argv)
    if args.command == "pull":
        print(f"ledger branch: {pull(args.dir) or 'not created yet'}")
    elif args.command == "publish":
        publish(args.dir, args.repo)
    elif args.command == "watch":
        if not pull(args.dir):
            print("not launched yet")
            return 0
        watch(args.dir, args.repo)
    else:
        return verify(args.repo, args.dir / "verify")
    return 0


if __name__ == "__main__":
    sys.exit(main())
