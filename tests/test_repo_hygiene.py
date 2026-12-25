"""Guards for a public repository: no data, secrets or large files may be tracked."""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
]


def tracked_files() -> list[Path]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True)
    return [ROOT / p for p in out.stdout.splitlines()]


def test_gitignore_blocks_data_and_secrets():
    text = (ROOT / ".gitignore").read_text()
    for pattern in ("data/*", "*.csv", "*.parquet", "*.duckdb", ".env", "logs/"):
        assert pattern in text


def test_env_example_has_placeholders_only():
    for line in (ROOT / ".env.example").read_text().splitlines():
        if line and not line.startswith("#"):
            assert line.split("=", 1)[1] in ("replace-me", "./data"), line


def test_no_tracked_data_outside_synthetic_fixtures():
    for p in tracked_files():
        rel = p.relative_to(ROOT).as_posix()
        if p.suffix in {".csv", ".parquet", ".duckdb", ".db", ".sqlite"}:
            assert rel.startswith("tests/fixtures/synthetic/"), rel


def test_no_large_or_secret_files_tracked():
    for p in tracked_files():
        if not p.exists():
            continue
        assert p.stat().st_size < 1_000_000, p
        if p.name == "test_repo_hygiene.py":
            continue
        text = p.read_text(errors="ignore")
        for pat in SECRET_PATTERNS:
            assert not pat.search(text), f"possible secret in {p}"


def test_research_evidence_is_never_a_model_input():
    """Qualitative research must stay out of the numerical forecasting path."""
    pkg = ROOT / "src" / "notadegen"
    paths = [*(pkg / "models").glob("*.py"), *(pkg / "evaluation").glob("*.py"),
             pkg / "prospective.py", pkg / "matches.py", pkg / "ledger.py"]
    for p in paths:
        text = p.read_text(encoding="utf-8")
        assert "notadegen.research" not in text and "evidence.jsonl" not in text, p


def test_no_wagering_features():
    """No stake sizing or order placement. Ranking combos is allowed (docs/combos.md)."""
    pat = re.compile(r"\b(kelly|stake_size|place_order|submit_order|bankroll)\b", re.I)
    for p in (ROOT / "src").rglob("*.py"):
        assert not pat.search(p.read_text(encoding="utf-8")), p
