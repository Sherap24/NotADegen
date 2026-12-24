"""Registry and acquisition of permitted source files.

Only CC0 openfootball files are fetched automatically. Files are pinned to a commit so a build is
reproducible; ``ref="master"`` fetches the latest. football-data.co.uk is never downloaded by this
code: its terms restrict automated and AI-driven collection, so it is supported only as a manual,
local import (``notadegen.ingest.football_data``) of files the owner downloaded personally.
"""

from __future__ import annotations

import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from notadegen.snapshots import Snapshot, SnapshotStore
from notadegen.timeutil import utc_now

ENGLAND = "openfootball/england"
FOOTBALL_JSON = "openfootball/football.json"

# Commits inspected and validated on 2026-12-09 (see docs/data_sources.md).
PINNED_REFS = {
    ENGLAND: "c889666310d4b0197d5e74a3a2d0946b78473fbc",
    FOOTBALL_JSON: "e0819dc1af0f2e38c95e7c402529725d16316b71",
}

COMPETITION_KEY = "eng.1"
FIRST_SEASON, LAST_SEASON = 2000, 2026  # start years; 2026 = 2026/27 (in progress)
JSON_FIRST_SEASON = 2010
KICKOFF_TZ = "Europe/London"


@dataclass(frozen=True)
class SourceFile:
    repo: str
    path: str
    season_label: str  # "2024/25"
    kind: str  # "txt" | "json"

    @property
    def provider(self) -> str:
        return "openfootball-txt" if self.kind == "txt" else "openfootball"


def season_label(start_year: int) -> str:
    return f"{start_year}/{str(start_year + 1)[2:]}"


def season_dir(start_year: int) -> str:
    return f"{start_year}-{str(start_year + 1)[2:]}"


def epl_files(first: int = FIRST_SEASON, last: int = LAST_SEASON) -> list[SourceFile]:
    out = []
    for y in range(first, last + 1):
        out.append(SourceFile(ENGLAND, f"{season_dir(y)}/1-premierleague.txt",
                              season_label(y), "txt"))
        if y >= JSON_FIRST_SEASON:
            out.append(SourceFile(FOOTBALL_JSON, f"{season_dir(y)}/en.1.json",
                                  season_label(y), "json"))
    return out


def raw_url(repo: str, ref: str, path: str) -> str:
    return f"https://raw.githubusercontent.com/{repo}/{ref}/{path}"


def _git_head(path: Path) -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"],
                             capture_output=True, text=True, check=True, timeout=30)
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def _fetch(req: urllib.request.Request, *, attempts: int = 5) -> bytes:
    """Read one file, waiting and retrying when the host is rate limiting (429) or failing (5xx)."""
    for i in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - fixed host
                return resp.read()
        except urllib.error.HTTPError as exc:
            if i == attempts - 1 or not (exc.code == 429 or exc.code >= 500):
                raise
            asked = (exc.headers.get("Retry-After") or "") if exc.headers else ""
            time.sleep(min(max(int(asked) if asked.isdecimal() else 0, 5 * 2**i), 60))
    raise AssertionError("unreachable")


def acquire(
    store: SnapshotStore,
    files: list[SourceFile],
    *,
    refs: dict[str, str] | None = None,
    local_dirs: dict[str, Path] | None = None,
    pause_s: float = 0.2,
    now: datetime | None = None,
) -> list[tuple[SourceFile, Snapshot]]:
    """Save every file as an immutable snapshot and return (file, snapshot) pairs.

    ``local_dirs`` maps a repo to a local clone (manual import); otherwise files are fetched over
    HTTPS from raw.githubusercontent.com. The observation time is the real time we read the file.
    """
    refs = {**PINNED_REFS, **(refs or {})}
    local_dirs = local_dirs or {}
    out = []
    for f in files:
        if f.repo in local_dirs:
            root = Path(local_dirs[f.repo])
            ref = _git_head(root) or "local-unknown-commit"
            content = (root / f.path).read_bytes()
        else:
            ref = refs[f.repo]
            req = urllib.request.Request(raw_url(f.repo, ref, f.path),
                                         headers={"User-Agent": "notadegen-research"})
            content = _fetch(req)
            time.sleep(pause_s)
        snap = store.save(content, raw_url(f.repo, ref, f.path), now or utc_now(),
                          content_type="text/plain" if f.kind == "txt" else "application/json")
        out.append((f, snap))
    return out


def ref_of(snapshot: Snapshot) -> str:
    """Commit recorded in a snapshot's raw.githubusercontent URL."""
    parts = snapshot.source_url.split("/")
    return parts[5] if len(parts) > 5 else "unknown"
