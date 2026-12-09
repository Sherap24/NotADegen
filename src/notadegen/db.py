"""DuckDB helpers. The database file lives under data/ and is never committed."""

from __future__ import annotations

from pathlib import Path

import duckdb

from notadegen.schema import SCHEMA_VERSION, TABLES, ddl


def connect(path: Path | str = ":memory:", *, read_only: bool = False
            ) -> duckdb.DuckDBPyConnection:
    """Open the database. Readers use ``read_only`` so several processes (CLI, dashboard,
    collection jobs) can read at once; DuckDB allows one writer."""
    if read_only and str(path) != ":memory:":
        return duckdb.connect(str(path), read_only=True)
    return duckdb.connect(str(path))


def create_schema(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("SET TimeZone = 'UTC'")
    for t in TABLES:
        con.execute(ddl(t))
    con.execute("CREATE TABLE IF NOT EXISTS schema_meta (key VARCHAR PRIMARY KEY, value VARCHAR)")
    con.execute(
        "INSERT OR REPLACE INTO schema_meta VALUES ('schema_version', ?)", [SCHEMA_VERSION]
    )


def insert_rows(con: duckdb.DuckDBPyConnection, table: str, rows: list[dict]) -> int:
    if not rows:
        return 0
    cols = list(rows[0])
    placeholders = ", ".join("?" for _ in cols)
    con.executemany(
        f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders})",
        [[r[c] for c in cols] for r in rows],
    )
    return len(rows)
