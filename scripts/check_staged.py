"""Pre-commit safety check for a public repo: run before every commit.

Fails if staged files include data files outside the synthetic fixtures, files over 1 MB, .env
files, or text matching common secret formats. Usage: uv run python scripts/check_staged.py
"""

import re
import subprocess
import sys
from pathlib import Path

DATA_SUFFIXES = {".csv", ".parquet", ".duckdb", ".db", ".sqlite", ".xlsx", ".xls"}
SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bgh[pousr]_[A-Za-z0-9]{30,}\b|\bsk-[A-Za-z0-9_-]{20,}\b"
    r"|\bAKIA[0-9A-Z]{16}\b|(?i:(api[_-]?key|secret|token|password)\s*[=:]\s*['\"]?[A-Za-z0-9/+_-]{16,})"
)
ALLOW_SECRET_TEXT = {"scripts/check_staged.py", "tests/test_repo_hygiene.py"}


def main() -> int:
    names = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
        capture_output=True, text=True, check=True,
    ).stdout.split()
    problems = []
    for name in names:
        p = Path(name)
        if p.name == ".env" or (p.name.startswith(".env.") and p.name != ".env.example"):
            problems.append(f"{name}: env file")
        if p.suffix.lower() in DATA_SUFFIXES and not name.startswith("tests/fixtures/synthetic/"):
            problems.append(f"{name}: data file outside synthetic fixtures")
        blob = subprocess.run(["git", "show", f":{name}"], capture_output=True, check=True).stdout
        if len(blob) > 1_000_000:
            problems.append(f"{name}: {len(blob)} bytes (> 1 MB)")
        if name not in ALLOW_SECRET_TEXT and SECRET.search(blob.decode("utf-8", "ignore")):
            problems.append(f"{name}: matches a secret pattern")
    for p in problems:
        print("BLOCK", p)
    print(f"checked {len(names)} staged files, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
