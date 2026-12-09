"""Research evidence import (invented example items)."""

import json
from datetime import UTC, datetime

import pytest

from notadegen.research import TEMPLATE, EvidenceError, EvidenceStore, validate_item

NOW = datetime(2026, 12, 12, tzinfo=UTC)
ITEM = {**TEMPLATE[0], "team": "Northbridge FC", "home": "Northbridge FC", "away": "AFC Southvale"}


def test_valid_item_gets_id_and_is_never_a_model_input():
    v = validate_item(ITEM, NOW)
    assert v["evidence_id"] and v["model_input"] is False
    assert v["published_at_utc"].endswith("+00:00")


@pytest.mark.parametrize("change,msg", [
    ({"source_url": ""}, "missing"),
    ({"source_url": "ftp://x"}, "http"),
    ({"status": "probably"}, "status"),
    ({"category": "gossip"}, "category"),
    ({"retrieved_at_utc": "2026-12-11T12:00:00"}, "timezone"),
    ({"retrieved_at_utc": "2027-01-01T00:00:00Z"}, "future"),
    ({"published_at_utc": "2026-12-11T13:00:00Z"}, "after retrieved"),
])
def test_invalid_items_rejected(change, msg):
    with pytest.raises(EvidenceError, match=msg):
        validate_item({**ITEM, **change}, NOW)


def test_unknown_publication_time_stays_unknown():
    assert validate_item({**ITEM, "published_at_utc": ""}, NOW)["published_at_utc"] is None


def test_import_is_all_or_nothing_and_idempotent(tmp_path):
    st = EvidenceStore(tmp_path / "evidence.jsonl")
    bad = st.import_items([ITEM, {**ITEM, "status": "x"}], source_file="a.json", now=NOW)
    assert bad["imported"] == 0 and bad["errors"] and st.items() == []
    ok = st.import_items([ITEM], source_file="a.json", now=NOW)
    assert ok["imported"] == 1
    assert st.import_items([ITEM], source_file="a.json", now=NOW)["duplicates"] == 1
    upd = {**ITEM, "status": "confirmed", "claim": "Ruled out (club statement)."}
    assert st.import_items([upd], source_file="b.json", now=NOW)["imported"] == 1
    f = st.for_fixture("Northbridge", "Southvale", "2026-12-13")
    assert set(f["status"]) == {"confirmed", "reported"}
    assert st.for_fixture("Other", "Team", "2026-12-13").empty


def test_csv_and_json_parsing(tmp_path):
    from notadegen.research import FIELDS, parse_file
    j = tmp_path / "x.json"
    j.write_text(json.dumps({"items": [ITEM]}))
    assert parse_file(j)[0]["team"] == "Northbridge FC"
    c = tmp_path / "x.csv"
    c.write_text(",".join(FIELDS) + "\n" + ",".join(str(ITEM.get(k, "")) for k in FIELDS) + "\n")
    assert validate_item(parse_file(c)[0], NOW)["category"] == "injury"
