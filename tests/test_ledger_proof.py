"""Outside proof of time: proof files, workflows and verification (invented data; no network)."""

import base64
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FLOWS = ROOT / ".github" / "workflows"
KICKOFF = datetime(2030, 11, 30, 15, 0, tzinfo=UTC)
CALENDAR = b"https://calendar.example"


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("ledger_proof",
                                                  ROOT / "scripts" / "ledger_proof.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- synthetic ledgers, proofs and blocks ---------------------------------------------------------
def ledger_lines(n, kickoff=KICKOFF):
    return b"".join(json.dumps({"seq": i, "home": "Alpha", "away": "Bravo", "horizon": "T-24h",
                                "kickoff_utc": kickoff.isoformat()}).encode() + b"\n"
                    for i in range(n))


def sha(data):
    return hashlib.sha256(data).digest()


def var(data):
    assert len(data) < 128
    return bytes([len(data)]) + data


def number(n):
    out = b""
    while n >= 128:
        out, n = out + bytes([n & 127 | 128]), n >> 7
    return out + bytes([n])


def make_ots(tool, ledger, height=None):
    """A proof for these ledger bytes and the Merkle root it commits to. With a height it holds a
    Bitcoin claim beside the pending one, as an upgraded proof does."""
    nonce, salt = b"n" * 16, b"s" * 8
    pending = b"\x00" + tool.PENDING + var(var(CALENDAR))
    promised = sha(sha(ledger) + nonce)
    body = pending
    if height is not None:
        body = (b"\xff" + pending + b"\xf1" + var(salt) + b"\x08\x00" + tool.BITCOIN
                + var(number(height)))
    raw = tool.OTS_MAGIC + b"\x01\x08" + sha(ledger) + b"\xf0" + var(nonce) + b"\x08" + body
    return raw, sha(salt + promised)


def make_header(root, at):
    return b"\x01" + bytes(35) + root + int(at.timestamp()).to_bytes(4, "little") + bytes(8)


def name_of(ledger):
    return f"{ledger.count(b'\n'):06d}-{hashlib.sha256(ledger).hexdigest()}.ots"


# --- proof files ----------------------------------------------------------------------------------
def test_parse_replays_the_hash_steps(tool):
    data = ledger_lines(3)
    raw, _ = make_ots(tool, data)
    digest, claims = tool.parse_ots(raw)
    assert digest == hashlib.sha256(data).hexdigest() and tool.blocks(claims) == []
    raw, root = make_ots(tool, data, height=900_000)
    digest, more = tool.parse_ots(raw)
    assert tool.blocks(more) == [(900_000, root)] and more > claims


def test_damaged_proofs_are_refused(tool):
    raw, _ = make_ots(tool, ledger_lines(1), height=5)
    for bad in (b"", raw[1:], raw[:-1], raw + b"x", raw.replace(b"\xf1", b"\x67"),
                raw + b"\x00" * tool.MAX_PROOF_BYTES, tool.OTS_MAGIC + b"\x01\x02" + bytes(20)):
        with pytest.raises(ValueError):
            tool.parse_ots(bad)
    start = tool.OTS_MAGIC + b"\x01\x08" + bytes(32)
    with pytest.raises(ValueError, match="too deep"):
        tool.parse_ots(start + b"\x08" * 5000)


def test_block_needs_the_root_and_real_work(tool):
    root = sha(b"root")
    header = make_header(root, KICKOFF)
    assert tool.block_time(root, header, min_bits=0) == KICKOFF
    with pytest.raises(ValueError, match="proof of work"):
        tool.block_time(root, header)  # a made-up block, at the real threshold
    with pytest.raises(ValueError, match="does not contain"):
        tool.block_time(sha(b"other"), header, min_bits=0)
    with pytest.raises(ValueError, match="not a block header"):
        tool.block_time(root, header[:-1], min_bits=0)


# --- what the proofs show -------------------------------------------------------------------------
def test_earliest_covering_proof_and_its_precision(tool):
    hour = timedelta(hours=1)
    records = [json.loads(x) for x in ledger_lines(5).splitlines()]
    chain = [(2, KICKOFF - 5 * hour), (1, KICKOFF - 9 * hour), (3, KICKOFF - hour),
             (4, KICKOFF + 3 * hour)]
    log = [(4, KICKOFF - timedelta(seconds=1))]
    rows = tool.report(records, log, chain, waiting=[5])
    assert [r["bitcoin"] for r in rows] == ["before kickoff", "before kickoff",
                                            "too close to say", "after kickoff", "pending"]
    assert rows[0]["bitcoin_at"] == KICKOFF - 9 * hour
    assert [r["sigstore"] for r in rows] == ["before kickoff"] * 4 + ["none"]
    # A calendar's promise alone proves nothing.
    assert [r["proven"] for r in rows] == [True] * 4 + [False]
    assert tool.verdict(KICKOFF, KICKOFF, timedelta(0)) == "after kickoff"
    assert tool.verdict(KICKOFF - 2 * hour, KICKOFF, 2 * hour) == "too close to say"


def test_bitcoin_proofs_sorts_good_pending_changed_and_unread(tool):
    data = ledger_lines(4)
    parts = [ledger_lines(n) for n in (1, 2, 3, 4)]
    known = tool.versions(data)
    assert known[hashlib.sha256(parts[1]).hexdigest()] == 2
    raws = [make_ots(tool, p, height=None if n == 1 else 100 + n) for n, p in enumerate(parts)]
    files = {name_of(p): raw for p, (raw, _) in zip(parts, raws, strict=True)}
    removed = b"a record that was later removed\n"
    files[name_of(removed)] = make_ots(tool, removed, height=7)[0]

    def header(height):
        if height == 102:
            raise OSError("no connection")
        root = raws[height - 100][1] if height == 100 else sha(b"another block")
        return make_header(root, KICKOFF)

    done, waiting, problems, unchecked = tool.bitcoin_proofs(files, known, header, min_bits=0)
    assert done == [(1, KICKOFF)] and waiting == [2]
    assert len(unchecked) == 1 and "no connection" in unchecked[0]
    assert len(problems) == 2
    assert any("changed or removed" in p for p in problems)
    assert any("does not contain this proof" in p for p in problems)


def test_attestations_are_looked_up_for_published_versions_only(tool):
    data, known = ledger_lines(3), tool.versions(ledger_lines(3))
    sizes = [len(ledger_lines(n)) for n in (1, 3)] + [7]  # 7 is no version of this ledger

    def lookup(path, repo):
        return KICKOFF if path.read_bytes() == data else None

    assert tool.attested(data, sizes, known, "o/r", lookup) == ([(3, KICKOFF)], [])

    def broken(path, repo):
        raise FileNotFoundError("gh is not installed")

    done, unchecked = tool.attested(data, sizes, known, "o/r", broken)
    assert done == [] and "not installed" in unchecked[0]


def test_attestation_check_pins_workflow_and_branch(tool, monkeypatch):
    calls, answer = [], {}

    def run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, answer["code"], answer["out"], answer["err"])

    monkeypatch.setattr(tool.subprocess, "run", run)
    times = [{"timestamp": "2030-11-30T14:00:05Z"}, {"timestamp": "2030-11-30T15:00:00+01:00"}]
    answer.update(code=0, err="", out=json.dumps(
        [{"verificationResult": {"verifiedTimestamps": times}}]))
    assert tool.attestation_time(Path("x"), "o/r") == datetime(2030, 11, 30, 14, 0, tzinfo=UTC)
    cmd = " ".join(calls[0])
    assert "--signer-workflow o/r/.github/workflows/public-forecasts.yml" in cmd
    assert "--source-ref refs/heads/main" in cmd and "--deny-self-hosted-runners" in cmd
    answer.update(code=1, out="", err="Error: no attestations found")
    assert tool.attestation_time(Path("x"), "o/r") is None
    answer.update(err="could not connect")
    with pytest.raises(OSError, match="could not connect"):
        tool.attestation_time(Path("x"), "o/r")


# --- storing the proofs ---------------------------------------------------------------------------
def _git(repo, *args, data=None, env=None):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                           *args], check=True, stdout=subprocess.PIPE, input=data,
                          env={**os.environ, **(env or {})}).stdout


class FakeGitHub:
    """Answers the API calls ``commit`` makes by writing to a bare repository."""

    def __init__(self, repo):
        self.repo, self.calls = repo, 0

    def __call__(self, method, path, body):
        self.calls += 1
        part = path.split("/git/")[1]
        if part == "blobs":
            return {"sha": self.blob(base64.b64decode(body["content"]))}
        if part == "trees":
            env = {"GIT_INDEX_FILE": str(self.repo / f"index{self.calls}")}
            if base := body.get("base_tree"):
                _git(self.repo, "read-tree", base, env=env)
            for t in body["tree"]:
                blob = t.get("sha") or self.blob(t["content"].encode())
                _git(self.repo, "update-index", "--add", "--cacheinfo",
                     f"{t['mode']},{blob},{t['path']}", env=env)
            return {"sha": _git(self.repo, "write-tree", env=env).decode().strip()}
        if part == "commits":
            assert not {"author", "committer", "signature"} & set(body)
            parents = [x for p in body["parents"] for x in ("-p", p)]
            return {"sha": _git(self.repo, "commit-tree", body["tree"], *parents, "-m",
                                body["message"]).decode().strip()}
        assert part == ("refs" if method == "POST" else "refs/heads/ledger-proofs")
        assert body.get("ref", "refs/heads/ledger-proofs") == "refs/heads/ledger-proofs"
        assert body.get("force") in (None, False)
        _git(self.repo, "update-ref", "refs/heads/ledger-proofs", body["sha"])
        return {}

    def blob(self, raw):
        return _git(self.repo, "hash-object", "-w", "--stdin", data=raw).decode().strip()

    def set_ledger(self, data):
        tree = _git(self.repo, "mktree",
                    data=f"100644 blob {self.blob(data)}\tforecasts.jsonl\n".encode())
        new = _git(self.repo, "commit-tree", tree.decode().strip(), "-m", "x").decode().strip()
        _git(self.repo, "update-ref", "refs/heads/ledger", new)


@pytest.fixture
def github(tmp_path, monkeypatch):
    bare, clone = tmp_path / "remote.git", tmp_path / "clone"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    subprocess.run(["git", "init", "-q", str(clone)], check=True)
    _git(clone, "remote", "add", "origin", str(bare))
    monkeypatch.chdir(clone)
    return FakeGitHub(bare)


def names(folder):
    return sorted(p.name for p in folder.iterdir())


def test_stamp_store_upgrade_round_trip(tool, github, tmp_path):
    runs = iter(range(100))

    def fresh():
        return tmp_path / f"work{next(runs)}"

    assert tool.prepare(fresh()) is False  # no ledger yet
    one, two = ledger_lines(2), ledger_lines(5)
    github.set_ledger(one)
    work = fresh()
    assert tool.prepare(work) is True
    assert [n + ".ots" for n in names(work / "new")] == [name_of(one)]
    github.set_ledger(two)  # the ledger grows while the stamp is being made
    (work / "out" / name_of(one)).write_bytes(make_ots(tool, one)[0])
    assert tool.commit(work, "o/r", api=github)
    assert tool.commit(work, "o/r", api=github) is None  # same file again

    work = fresh()
    assert tool.prepare(work) is True
    assert [n + ".ots" for n in names(work / "new")] == [name_of(two)]
    assert names(work / "pending") == [name_of(one)]
    (work / "out" / name_of(two)).write_bytes(make_ots(tool, two, height=9)[0])
    (work / "out" / name_of(one)).write_bytes(make_ots(tool, one, height=8)[0])
    ref = tool.commit(work, "o/r", api=github)
    assert tool.fetch("origin", "ledger-proofs") == ref
    stored = tool.read_proofs(ref)
    assert sorted(stored) == [name_of(one), name_of(two)]
    assert stored[name_of(one)] == make_ots(tool, one, height=8)[0]
    assert tool.git("show", f"{ref}:README.md")  # kept from the first commit
    work = fresh()
    assert tool.prepare(work) is False  # stamped and complete: nothing to do


def test_store_refuses_anything_but_a_real_step_forward(tool, github, tmp_path):
    data = ledger_lines(2)
    github.set_ledger(data)
    work = tmp_path / "work"
    tool.prepare(work)
    out, good = work / "out", name_of(data)
    other = b"not the ledger\n"
    wrong_count = "000009" + good[6:]
    for name, raw in ((name_of(other), make_ots(tool, other)[0]), (wrong_count, b"x"),
                      (wrong_count, make_ots(tool, data)[0]), ("index.html", b"x"), (good, b"x")):
        (out / name).write_bytes(raw)
        with pytest.raises(SystemExit, match="1 files were refused"):
            tool.commit(work, "o/r", api=github)
        assert tool.fetch("origin", "ledger-proofs") is None
        (out / name).unlink()
    # One bad file does not hold up a good one.
    (out / good).write_bytes(make_ots(tool, data, height=3)[0])
    (out / "index.html").write_bytes(b"x")
    with pytest.raises(SystemExit, match="1 files were refused"):
        tool.commit(work, "o/r", api=github)
    assert list(tool.read_proofs(tool.fetch("origin", "ledger-proofs"))) == [good]
    # A stored Bitcoin proof is never swapped for a weaker file.
    (out / "index.html").unlink()
    (out / good).write_bytes(make_ots(tool, data)[0])
    with pytest.raises(SystemExit):
        tool.commit(work, "o/r", api=github)


def test_unreadable_remote_stops_the_run(tool, github, tmp_path):
    with pytest.raises(SystemExit, match="could not read"):
        tool.prepare(tmp_path / "w", remote=str(tmp_path / "missing.git"))


def test_verify_end_to_end(tool, github, monkeypatch, capsys):
    data = ledger_lines(3)
    github.set_ledger(data)
    fetch = tool.fetch
    monkeypatch.setattr(tool, "fetch", lambda _, branch, full: fetch("origin", branch, full=full))
    monkeypatch.setattr(tool, "attestation_time", None)
    monkeypatch.setattr(tool, "attested", lambda *a: ([(3, KICKOFF - timedelta(hours=1))], []))
    assert tool.verify("o/r") == 0
    text = capsys.readouterr().out
    assert "3 records: attestation 2030-11-30 14:00 (before kickoff); Bitcoin none" in text
    assert "3 of 3 records have outside proof" in text
    monkeypatch.setattr(tool, "attested", lambda *a: ([], ["gh is not installed"]))
    assert tool.verify("o/r") == 2
    assert "0 of 3 records" in capsys.readouterr().out


# --- workflows ------------------------------------------------------------------------------------
def job(flow, name):
    """The text of one job. PyYAML is not a dependency, so this goes by indentation."""
    text = (FLOWS / flow).read_text(encoding="utf-8").split("\njobs:\n")[1]
    parts = re.split(r"^  ([a-z-]+):\n", text, flags=re.M)
    return re.sub(r"(^|\s)#.*", "", dict(zip(parts[1::2], parts[2::2], strict=True))[name])


def permissions(text):
    block = re.search(r"^    permissions:\n((?:      .+\n)+)", text, re.M)
    return dict(re.findall(r"([a-z-]+): (\w+)", block[1]))


def test_forecasts_do_not_depend_on_attestation():
    forecast, attest = job("public-forecasts.yml", "forecast"), job("public-forecasts.yml",
                                                                    "attest")
    assert "needs:" not in forecast and "attest" not in forecast
    assert permissions(forecast) == {"contents": "write"}
    after = forecast.split("scripts/public_ledger.py publish")[1]
    assert after.count("- name:") == 1 and "continue-on-error: true" in after
    assert "needs: forecast" in attest and "\n    continue-on-error: true" in attest
    assert permissions(attest) == {"id-token": "write", "attestations": "write"}
    assert "secrets." not in attest and "run:" not in attest
    # The queue that keeps forecast runs apart must not include the attestation.
    head = (FLOWS / "public-forecasts.yml").read_text(encoding="utf-8").split("\njobs:\n")[0]
    assert "concurrency:" not in head and "group: public-ledger" in forecast


def test_the_job_that_runs_other_code_cannot_write():
    stamp, store = job("public-proof.yml", "stamp"), job("public-proof.yml", "store")
    assert permissions(stamp) == {"contents": "read"}
    assert permissions(store) == {"contents": "write"}
    assert "ots-requirements" in stamp and "--require-hashes" in stamp
    assert not re.search(r"\b(uv|pip|pipx|npm|ots) ", store)
    text = (FLOWS / "public-proof.yml").read_text(encoding="utf-8")
    assert "secrets." not in text
    assert text.count("${{ github.token }}") == 1 and "github.token" in store
    # Nothing is pasted into a shell script, so nothing can be injected into one.
    for flow in ("public-proof.yml", "public-forecasts.yml"):
        body = (FLOWS / flow).read_text(encoding="utf-8")
        for script in re.findall(r"run: \|\n((?:          .*\n|\n)+)", body):
            assert "${{" not in script


def test_store_script_needs_only_the_standard_library():
    text = (ROOT / "scripts" / "ledger_proof.py").read_text(encoding="utf-8")
    used = set(re.findall(r"^\s*(?:from|import) (\w+)", text, re.M))
    assert used <= set(sys.stdlib_module_names)


def test_client_is_pinned_and_stays_out_of_the_project():
    text = (ROOT / ".github" / "ots-requirements.txt").read_text(encoding="utf-8")
    pins = re.findall(r"^([a-z-]+)==\S+ \\\n    --hash=sha256:[0-9a-f]{64}", text, re.M)
    assert "opentimestamps-client" in pins
    assert len(pins) == len(re.findall(r"^[a-z]", text, re.M))
    for f in ("pyproject.toml", "uv.lock"):
        assert "opentimestamps" not in (ROOT / f).read_text(encoding="utf-8")


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("timeout"), reason="needs bash")
def test_stamp_step_survives_calendar_outages(tmp_path):
    """Runs the workflow's own shell step with a stand-in for the client."""
    step = job("public-proof.yml", "stamp").split("name: Stamp and upgrade")[1]
    script = re.search(r"run: \|\n((?:          .*\n)+)", step)[1]
    script = "\n".join(line[10:] for line in script.splitlines())
    work, client = tmp_path / "build" / "ledger_proof", tmp_path / "build/ots-env/bin/ots"
    client.parent.mkdir(parents=True)
    client.write_text('#!/bin/bash\n[ -e "$DOWN" ] && exit 1\nf="${@: -1}"\n'
                      'if [ "$2" = stamp ]; then echo new > "$f.ots"\n'
                      'else case "$f" in *late*) exit 1;; *) echo full > "$f";; esac; fi\n')
    client.chmod(0o755)
    for part in ("new", "pending", "out"):
        (work / part).mkdir(parents=True)
    (work / "new" / "a").write_text("ledger")
    for f in ("b.ots", "late.ots"):
        (work / "pending" / f).write_text("old")

    def run(down):
        flag, output = tmp_path / "down", tmp_path / "output"
        flag.unlink(missing_ok=True)
        if down:
            flag.touch()
        output.write_text("")
        subprocess.run(["bash", "-e", "-c", script], cwd=tmp_path, check=True,
                       stdout=subprocess.DEVNULL,
                       env={**os.environ, "DOWN": str(flag), "GITHUB_OUTPUT": str(output)})
        return output.read_text()

    assert run(down=True) == "" and names(work / "out") == []
    assert run(down=False) == "stamped=true\n"
    assert names(work / "out") == ["a.ots", "b.ots"]


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("cmp"), reason="needs bash")
def test_only_a_changed_ledger_is_attested(github, tmp_path):
    step = job("public-forecasts.yml", "forecast").split("scripts/public_ledger.py publish")[1]
    script = re.search(r"run: \|\n((?:          .*\n?)+)", step)[1]
    script = "\n".join(line[10:] for line in script.splitlines())
    work = Path.cwd() / "build" / "public_ledger"
    work.mkdir(parents=True)
    old, new = ledger_lines(1), ledger_lines(2)
    github.set_ledger(old)
    _git(Path.cwd(), "fetch", "-q", "origin", "refs/heads/ledger")
    parent = _git(Path.cwd(), "rev-parse", "FETCH_HEAD").decode()

    def run(ledger, parent):
        (work / "forecasts.jsonl").write_bytes(ledger)
        (work / ".parent").write_text(parent)
        output = tmp_path / "output"
        output.write_text("")
        subprocess.run(["bash", "-e", "-c", script], cwd=work, check=True,
                       env={**os.environ, "GITHUB_OUTPUT": str(output)})
        return output.read_text()

    assert run(old, parent) == ""
    assert run(new, parent) == f"sha256={hashlib.sha256(new).hexdigest()}\n"
    assert run(old, "") == f"sha256={hashlib.sha256(old).hexdigest()}\n"
