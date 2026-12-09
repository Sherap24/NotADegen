"""Print the field-by-season availability matrix for football-data.co.uk CSVs the owner has
downloaded personally into a local folder.

This script does not download anything. football-data.co.uk's terms exclude automated (bot,
scraper or AI) collection for commercial or data-training products, so the project only reads
files a person saved by hand. Files are expected to be named by season code, e.g. ``E0_2425.csv``
or ``2425.csv`` (the four digits are the season). Nothing is copied into git.

Usage: uv run python scripts/football_data_matrix.py --dir C:\\path\\to\\football-data
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from notadegen.audit.coverage import matrix_markdown, profile_csv


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="folder with personally downloaded CSVs")
    args = ap.parse_args()
    profiles = {}
    for path in sorted(Path(args.dir).glob("*.csv")):
        m = re.search(r"(\d{2})(\d{2})", path.stem)
        if not m:
            print(f"skip {path.name}: no season code in the name")
            continue
        a, b = m.groups()
        century = "19" if a > "90" else "20"
        profiles[f"{century}{a}/{b}"] = profile_csv(path.read_bytes())
    print(matrix_markdown(profiles))


if __name__ == "__main__":
    main()
