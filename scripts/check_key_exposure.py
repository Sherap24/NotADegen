"""Check that your football-data.org key appears in no local data, log or report file.

Prints only counts and file names, never the key or any matching line. Run from the NotADegen
folder:  uv run python scripts/check_key_exposure.py   (exit 0 = clean, 1 = found, 2 = no key)
"""

from __future__ import annotations

import sys
from pathlib import Path

from notadegen.ingest.football_data_org import load_api_key

ROOTS = ["data", "app", "src", "scripts", "docs", "config", "tests"]


def main() -> int:
    key = load_api_key()
    if not key or len(key) < 8:
        print("no key found in the environment or .env; nothing to check")
        return 2
    needle = key.encode()
    hits, scanned = [], 0
    for root in ROOTS:
        base = Path(root)
        if not base.exists():
            continue
        for p in base.rglob("*"):
            if not p.is_file() or p.stat().st_size > 200_000_000:
                continue
            scanned += 1
            try:
                if needle in p.read_bytes():
                    hits.append(str(p))
            except OSError:
                continue
    print(f"scanned {scanned} files; files containing the key: {len(hits)}")
    for h in hits:
        print("  KEY FOUND IN", h)
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
