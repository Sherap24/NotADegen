import hashlib
import json
import subprocess
from datetime import UTC, datetime, timedelta

import pytest

from notadegen import bl1_history as history
from notadegen.cli import main


def test_acquisition_reads_pinned_git_objects(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    source = tmp_path / "2024-25" / "de.1.json"
    source.parent.mkdir()
    source.write_bytes(b'{"matches": []}')
    subprocess.run(["git", "-C", str(tmp_path), "add", "2024-25/de.1.json"], check=True)
    tree = subprocess.check_output(["git", "-C", str(tmp_path), "write-tree"], text=True).strip()
    monkeypatch.setattr(history, "REVISION", tree)
    source.write_bytes(b"dirty working copy")
    assert history._blob(tmp_path, "2024-25/de.1.json") == b'{"matches": []}'
    with pytest.raises(ValueError, match="missing pinned input"):
        history._blob(tmp_path, "2023-24/de.1.json")


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    teams = sorted(history.CLUBS)[:17] + ["Bayer Leverkusen"]
    matches = [
        {"team1": home, "team2": away, "date": "2024-08-24", "time": "15:30",
         "score": {"ft": [2, 1], "ht": [1, 0]}}
        for home in teams for away in teams if home != away
    ]
    repo = tmp_path / "source"
    data = tmp_path / "isolated"

    def blob(root, path):
        assert root == repo
        if path == "LICENSE.md":
            return b"CC0 1.0 Universal"
        assert path == "2024-25/de.1.json"
        return json.dumps({"matches": matches}).encode()

    monkeypatch.setattr(history, "_blob", blob)
    observed = datetime(2026, 12, 12, tzinfo=UTC)
    times = iter(observed + timedelta(minutes=i) for i in range(10))
    monkeypatch.setattr(history, "utc_now", lambda: next(times))
    monkeypatch.delenv("NOTADEGEN_DATA_DIR", raising=False)
    base = ["--data-dir", str(data)]
    command = base + ["bl1-build", "--source-dir", str(repo),
                      "--first-season", "2024", "--last-season", "2024"]
    return matches, data / "bl1", command, base + ["bl1-audit"]


def test_cli_build_and_audit_repeatable(pilot, capsys, monkeypatch):
    def deny_directory_rename(self, target):
        raise PermissionError("injected Windows directory rename failure")

    monkeypatch.setattr(history.Path, "rename", deny_directory_rename)
    _, root, command, audit = pilot
    assert main(command) == 0
    first = json.loads(capsys.readouterr().out)
    first_output = (root / first["bundle"] / "history.json").read_bytes()
    assert len(json.loads(first_output)["fixture"]) == 306
    assert json.loads(first_output)["fixture"][0]["kickoff_utc"] == "2024-08-24T13:30:00+00:00"
    assert first["output_sha256"] == hashlib.sha256(first_output).hexdigest()
    assert first["coverage"][0]["teams"] == 18
    assert first["coverage"][0]["results_ft"] == 306
    assert first["source_revision"] == history.REVISION
    assert main(command) == 0
    second = json.loads(capsys.readouterr().out)
    assert first["output_sha256"] == second["output_sha256"]
    assert first["inputs"][0]["sha256"] == second["inputs"][0]["sha256"]
    assert first["inputs"][0]["snapshot"] != second["inputs"][0]["snapshot"]
    assert main(audit) == 0
    assert json.loads(capsys.readouterr().out) == second

    (root / second["bundle"] / "history.json").write_bytes(b"corrupted")
    assert main(audit) == 1
    assert "output failed its hash check" in capsys.readouterr().err


@pytest.mark.parametrize(("name", "check"), [
    ("Unknown club", "unresolved_team"),
    ("Bayer 04 Leverkusen", "team_collision"),
])
def test_cli_rejects_identity_problems(pilot, capsys, name, check):
    matches, root, command, _ = pilot
    fixture = next(m for m in matches if m["team1"] == "Bayer Leverkusen")
    fixture["team1"] = name
    assert main(command) == 1
    report = json.loads(capsys.readouterr().out)
    assert any(i["check_name"] == check and name in i["detail"] for i in report["issues"])
    assert not (root / "current.json").exists()


def test_cli_reports_fixture_and_score_conflicts_and_result_gap(pilot, capsys):
    matches, root, command, _ = pilot
    matches.append({**matches[0], "score": {"ft": [3, 1]}})
    matches[1].pop("score")
    assert main(command) == 1
    report = json.loads(capsys.readouterr().out)
    checks = {i["check_name"] for i in report["issues"]}
    assert {"duplicate_fixture_id", "score_conflict", "result_gap"} <= checks
    assert not (root / "current.json").exists()


def test_failed_publication_keeps_verified_build(pilot, capsys, monkeypatch):
    matches, root, command, audit = pilot
    assert main(command) == 0
    first = json.loads(capsys.readouterr().out)
    manifest = (root / "current.json").read_bytes()
    matches[0]["score"]["ft"] = [3, 1]

    def fail_replace(source, destination):
        assert destination == root / "current.json"
        assert source.is_file()
        raise PermissionError("injected publication failure")

    with monkeypatch.context() as patch:
        patch.setattr(history.os, "replace", fail_replace)
        assert main(command) == 1
    assert "injected publication failure" in capsys.readouterr().err
    assert (root / "current.json").read_bytes() == manifest
    assert main(audit) == 0
    assert json.loads(capsys.readouterr().out) == first


def test_reschedule_and_reviewed_alias_keep_fixture_ids(pilot, capsys):
    matches, root, command, _ = pilot
    assert main(command) == 0
    first = json.loads(capsys.readouterr().out)
    before = json.loads((root / first["bundle"] / "history.json").read_bytes())
    matches[0].update(date="2025-01-04", round="Rescheduled")
    for match in matches:
        for side in ("team1", "team2"):
            if match[side] == "Bayer Leverkusen":
                match[side] = "Bayer 04 Leverkusen"
    assert main(command) == 0
    second = json.loads(capsys.readouterr().out)
    after = json.loads((root / second["bundle"] / "history.json").read_bytes())
    original = {f["fixture_id"]: f for f in before["fixture"]}
    moved = next(f for f in after["fixture"] if f["round"] == "Rescheduled")
    assert {f["fixture_id"] for f in after["fixture"]} == original.keys()
    assert original[moved["fixture_id"]]["kickoff_utc"] == "2024-08-24T13:30:00+00:00"
    assert moved["kickoff_utc"] == "2025-01-04T14:30:00+00:00"


@pytest.mark.parametrize(("change", "check", "detail"), [
    ({"date": "2025-03-30", "time": "02:30"}, "match_input", "nonexistent"),
    ({"date": "2024-10-27", "time": "02:30"}, "match_input", "ambiguous"),
    ({"date": "2025-07-01"}, "season_date", "2025-07-01"),
    ({"score": True}, "match_input", "score must be"),
    (None, "league_fixtures", "0 fixtures"),
])
def test_bad_input_keeps_current_build(pilot, capsys, change, check, detail):
    matches, root, command, audit = pilot
    assert main(command) == 0
    first = json.loads(capsys.readouterr().out)
    if change is None:
        matches.clear()
    else:
        matches[0].update(change)
    assert main(command) == 1
    rejected = json.loads(capsys.readouterr().out)
    assert any(i["check_name"] == check and detail in i["detail"] for i in rejected["issues"])
    assert main(audit) == 0
    assert json.loads(capsys.readouterr().out) == first


def test_audit_rejects_missing_input_from_both_manifest_copies(pilot, capsys):
    _, root, command, audit = pilot
    assert main(command) == 0
    report = json.loads(capsys.readouterr().out)
    report["inputs"].clear()
    updated = json.dumps(report).encode()
    (root / "current.json").write_bytes(updated)
    (root / report["bundle"] / "manifest.json").write_bytes(updated)
    assert main(audit) == 1
    assert "input inventory does not cover the declared seasons" in capsys.readouterr().err
