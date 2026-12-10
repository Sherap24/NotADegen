"""Explain a Champions League "kicked off more than 6 hours ago without a result" block.

Reads only local football-data.org snapshots (no network, no key). Prints, for the newest held
CL matches snapshot: when it was retrieved, the provider's own counters, and every match that
kicked off more than 6 hours before now without a final status, with the provider's raw
status, lastUpdated time and score. Club names are public; nothing personal is printed.

    uv run python scripts/diagnose_cl_results.py [--data-dir data]
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

from notadegen.cl.live import RESULT_GRACE, matches_url, standings_url
from notadegen.snapshots import SnapshotStore

FINAL_OR_EXCUSED = {"FINISHED", "AWARDED", "POSTPONED", "CANCELLED", "SUSPENDED"}


def main(argv: list[str] | None = None, now: datetime | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    args = ap.parse_args(argv)
    now = now or datetime.now(UTC)
    store = SnapshotStore(Path(args.data_dir))
    url = matches_url()
    snaps = sorted((s for s in store.list() if s.source_url == url and not s.is_synthetic),
                   key=lambda s: s.observed_at_utc)
    print(f"now {now:%Y-%m-%d %H:%M} UTC; held CL matches snapshots: {len(snaps)}")
    for s in snaps[-5:]:
        age = (now - s.observed_at_utc).total_seconds() / 3600
        print(f"  retrieved {s.observed_at_utc:%Y-%m-%d %H:%M:%S} UTC ({age:.1f} h ago) "
              f"{s.snapshot_id[:12]}")
    if not snaps:
        print("no CL snapshot held: run `uv run notadegen fetch-current --competition CL`")
        return 1
    snap = snaps[-1]
    data = json.loads(store.read(snap))
    print("provider resultSet:", json.dumps(data.get("resultSet")),
          "filters:", json.dumps(data.get("filters")))
    matches = data.get("matches", [])
    print("status counts:", dict(Counter(m.get("status") for m in matches)))
    late = []
    for m in matches:
        ko = datetime.fromisoformat(str(m.get("utcDate")).replace("Z", "+00:00"))
        if ko < now - RESULT_GRACE and m.get("status") not in FINAL_OR_EXCUSED:
            late.append((ko, m))
    print(f"matches kicked off more than {RESULT_GRACE} ago without a final status: {len(late)}")
    for ko, m in sorted(late, key=lambda x: x[0]):
        sc = m.get("score") or {}
        print(f"  {ko:%Y-%m-%d %H:%M} UTC  {m.get('homeTeam', {}).get('name')} v "
              f"{m.get('awayTeam', {}).get('name')}  status={m.get('status')}  "
              f"stage={m.get('stage')} md={m.get('matchday')}  "
              f"lastUpdated={m.get('lastUpdated')}  fullTime={json.dumps(sc.get('fullTime'))}")
    played = {}
    ssnaps = sorted((x for x in store.list() if x.source_url == standings_url()
                     and not x.is_synthetic), key=lambda x: x.observed_at_utc)
    if ssnaps:
        sdata = json.loads(store.read(ssnaps[-1]))
        print(f"standings snapshot retrieved {ssnaps[-1].observed_at_utc:%Y-%m-%d %H:%M:%S} UTC")
        for block in sdata.get("standings", []):
            if block.get("type", "TOTAL") != "TOTAL":
                continue
            for row in block.get("table", []):
                played[(row.get("team") or {}).get("id")] = row.get("playedGames")
    counted = 0
    for _ko, m in late:
        h = played.get((m.get("homeTeam") or {}).get("id"))
        a = played.get((m.get("awayTeam") or {}).get("id"))
        md = m.get("matchday")
        inc = md is not None and h is not None and a is not None and h >= md and a >= md
        counted += inc
        print(f"  standings playedGames: {m.get('homeTeam', {}).get('name')} {h}, "
              f"{m.get('awayTeam', {}).get('name')} {a} (matchday {md}"
              f"{', already counted' if inc else ''})")
    if late and counted:
        print(f"-> {counted} of these matches are already counted in the provider's standings "
              "but not marked finished in its matches feed: the two endpoints disagree "
              "(provider-side, or the two snapshots were taken at different times)")
    if late:
        newest_ko = max(k for k, _ in late)
        retrieved = snap.observed_at_utc
        if retrieved < newest_ko + timedelta(hours=2):
            print("-> the snapshot was retrieved before these matches could have finished: "
                  "fetch again")
        else:
            print("-> the snapshot was retrieved well after kickoff, yet the provider had not "
                  "marked these matches finished: provider not yet updated (upstream delay)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
