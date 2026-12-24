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
        con.execute("INSERT OR REPLACE INTO schema_meta VALUES ('active_ingest_run', ?)",
                    [run_row["run_id"]])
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
        con.execute("BEGIN")
        return _read_tables(con, names)
    finally:
        con.close()


def _read_tables(con, names) -> dict[str, list[dict]]:
    out = {}
    for name in names:
        cur = con.execute(f"SELECT * FROM {name}")
        cols = [d[0] for d in cur.description]
        out[name] = [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]
    return out


def read_build(db_path: Path | str) -> tuple[dict[str, list[dict]], dict | None]:
    """Read the canonical tables and their build metadata in one database snapshot."""
    con = connect(db_path, read_only=True)
    try:
        con.execute("SET TimeZone = 'UTC'")
        con.execute("BEGIN")
        return _read_tables(con, BUILT_TABLES), _active_run(con)
    finally:
        con.close()


def latest_run(db_path: Path | str) -> dict | None:
    con = connect(db_path, read_only=True)
    try:
        con.execute("SET TimeZone = 'UTC'")
        con.execute("BEGIN")
        return _active_run(con)
    finally:
        con.close()


def _active_run(con) -> dict | None:
    active = con.execute(
        "SELECT value FROM schema_meta WHERE key = 'active_ingest_run'").fetchone()
    runs = _read_tables(con, ("ingest_run",))["ingest_run"]
    if active is None:  # legacy database before the active-run pointer was recorded
        return max(runs, key=lambda row: row["started_at_utc"], default=None)
    return next(row for row in runs if row["run_id"] == active[0])
