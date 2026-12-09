import re
from pathlib import Path

import pytest

from notadegen.db import connect, create_schema
from notadegen.schema import PROVENANCE, SCHEMA_VERSION, TABLES

DOC = Path(__file__).resolve().parents[1] / "docs" / "schema.md"


def test_ddl_creates_every_table():
    con = connect()
    create_schema(con)
    rows = con.execute("SELECT table_name FROM information_schema.tables").fetchall()
    names = {r[0] for r in rows}
    assert {t.name for t in TABLES} <= names
    assert con.execute("SELECT value FROM schema_meta").fetchone()[0] == SCHEMA_VERSION


def test_create_schema_is_idempotent():
    con = connect()
    create_schema(con)
    create_schema(con)


def test_session_timezone_is_utc():
    con = connect()
    create_schema(con)
    assert con.execute("SELECT current_setting('TimeZone')").fetchone()[0] == "UTC"


@pytest.mark.parametrize("table", [t for t in TABLES if t.provenance], ids=lambda t: t.name)
def test_fact_tables_carry_provenance(table):
    names = [c.name for c in table.all_columns()]
    for col in PROVENANCE:
        assert col.name in names


@pytest.mark.parametrize("table", TABLES, ids=lambda t: t.name)
def test_timestamps_are_utc_typed(table):
    for col in table.all_columns():
        if col.name.endswith("_utc"):
            assert col.type == "TIMESTAMPTZ", col.name


@pytest.mark.parametrize("table", TABLES, ids=lambda t: t.name)
def test_primary_key_columns_exist_and_are_not_null(table):
    cols = {c.name: c for c in table.all_columns()}
    for k in table.primary_key:
        assert k in cols and not cols[k].nullable, f"{table.name}.{k}"


def test_schema_doc_covers_every_table_and_version():
    text = DOC.read_text(encoding="utf-8")
    documented = set(re.findall(r"^### `(\w+)`", text, flags=re.M))
    assert documented == {t.name for t in TABLES}
    assert SCHEMA_VERSION in text


def test_no_competition_specific_columns():
    """The canonical model must not hard-code a competition."""
    for t in TABLES:
        for c in t.all_columns():
            assert not re.search(r"epl|premier|ucl|champions", c.name, re.I), c.name
