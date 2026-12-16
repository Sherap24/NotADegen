"""First-start data build for the public read-only deployment (NOTADEGEN_PUBLIC=1).

A hosted copy starts with an empty ``data/`` folder because no data is ever committed. On first
start it rebuilds the CC0 openfootball history at the pinned commits (the same content hashes as
CI) and the retrospective validation reports, using the project's own CLI. It never fetches
football-data.org and never needs an API key, so the public view shows only CC0-derived data.
"""

from __future__ import annotations

import contextlib
import io
from pathlib import Path

import streamlit as st

# (label, CLI arguments). Order matters: evaluation needs the ingested history.
STEPS = [
    ("Premier League history (openfootball, pinned)", ["ingest"]),
    ("Champions League history (openfootball, pinned)", ["cl-ingest"]),
    ("Premier League backtest, v1 (validation)", ["evaluate", "--split", "validation"]),
    ("Premier League backtest, v2.1 (validation)",
     ["evaluate", "--split", "validation", "--model-version", "baseline_v2_1"]),
    ("Champions League backtest, v1 (validation)", ["cl-evaluate", "--split", "validation"]),
]


def _run(base: Path, args: list[str]) -> tuple[int, str]:
    from notadegen import cli

    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            code = cli.main(["--data-dir", str(base), *args])
        except SystemExit as exc:  # argparse or a command that exits
            code = exc.code if isinstance(exc.code, int) else 1
    return int(code or 0), out.getvalue()


@st.cache_resource(show_spinner=False)
def ensure_data(base: Path) -> bool:
    """Build the public data set once per server process. Returns True when the DB exists."""
    base = Path(base)
    base.mkdir(parents=True, exist_ok=True)
    with st.status("First start: building the public data set (a few minutes)...",
                   expanded=True) as status:
        for label, args in STEPS:
            st.write(label)
            code, log = _run(base, args)
            if code != 0:
                status.update(label=f"Data build stopped at: {label}", state="error")
                st.code(log[-3000:] or f"exit code {code}")
                return (base / "notadegen.duckdb").exists()
        status.update(label="Public data set ready", state="complete", expanded=False)
    return True
