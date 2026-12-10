"""Persist a build to DuckDB and read it back. The database lives under data/ (git-ignored)."""

from __future__ import annotations

from pathlib import Path

from notadegen.db import connect, create_schema, insert_rows
from notadegen.pipeline import BUILT_TABLES, BuildResult
from notadegen.schema import TABLES_BY_NAME

DB_NAME = "notadegen.duckdb"


def write_build(db_path: Path | str, build: BuildResult, run_row: dict) -> None:
    """Replace the built tables with this build (atomic: all or nothing)."""
    con = connect(db_path)
    try:
        create_schema(con)
        con.execute("BEGIN")
        for name in BUILT_TABLES:
            con.execute(f"DELETE FROM {name}")
            rows = build.tables[name]
            cols = [c.name for c in TABLES_BY_NAME[name].all_columns()]
            insert_rows(con, name, [{c: r.get(c) for c in cols} for r in rows])
        insert_rows(con, "ingest_run", [run_row])
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    finally:
        con.close()


def read_tables(db_path: Path | str, names=BUILT_TABLES) -> dict[str, list[dict]]:
    con = connect(db_path, read_only=True)
    try:
        con.execute("SET TimeZone = 'UTC'")
        out = {}
        for name in names:
            cur = con.execute(f"SELECT * FROM {name}")
            cols = [d[0] for d in cur.description]
            out[name] = [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]
        return out
    finally:
        con.close()


def latest_run(db_path: Path | str) -> dict | None:
    rows = read_tables(db_path, ("ingest_run",))["ingest_run"]
    return max(rows, key=lambda r: r["started_at_utc"]) if rows else None
