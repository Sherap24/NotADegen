"""Download EPL season CSVs from football-data.co.uk into the snapshot store and print the
field-by-season availability matrix.

NOT RUN IN M0: football-data.co.uk is blocked by the M0 session's network policy, and its terms
say the data is for private individuals and not for automated commercial or data-training use.
Run only after Asahi confirms this private, non-commercial research use is acceptable, from an
environment that allows the host. It is polite by design: one request at a time, a pause between
requests, a generic User-Agent, and files already in the store are not fetched again.

Usage: uv run python scripts/football_data_matrix.py --seasons 0001 1213 1920 2425 2526
"""

from __future__ import annotations

import argparse
import time
import urllib.request
from pathlib import Path

from notadegen.audit.coverage import matrix_markdown, profile_csv
from notadegen.snapshots import SnapshotStore
from notadegen.timeutil import utc_now

BASE = "https://www.football-data.co.uk/mmz4281/{season}/E0.csv"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", nargs="+", required=True, help="e.g. 1920 for 2019/20")
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--pause", type=float, default=3.0)
    args = ap.parse_args()

    store = SnapshotStore(Path(args.data_dir))
    have = {s.source_url: s for s in store.list()}
    profiles = {}
    for code in args.seasons:
        url = BASE.format(season=code)
        snap = have.get(url)
        if snap is None:
            req = urllib.request.Request(url, headers={"User-Agent": "notadegen-research/0.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                snap = store.save(resp.read(), url, utc_now(), content_type="text/csv")
            time.sleep(args.pause)
        label = f"20{code[:2]}/{code[2:]}" if code[:2] < "90" else f"19{code[:2]}/{code[2:]}"
        profiles[label] = profile_csv(store.read(snap))
    print(matrix_markdown(profiles))


if __name__ == "__main__":
    main()
