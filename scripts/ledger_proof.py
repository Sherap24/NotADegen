"""Outside proof of when the public forecasts existed (docs/public_ledger.md).

    prepare  copy out what needs stamping or upgrading (GitHub Actions)
    commit   check the new proof files and add them to the `ledger-proofs` branch (GitHub Actions)
    verify   report the earliest outside proof of every forecast; for anyone

Needs only Python 3.12 and git; `verify` also uses the GitHub CLI for the attestations. Nothing is
imported from the project, so the job that can write to the repository installs no packages.

A proof covers a file hash. The ledger only ever grows, so the hash of its first N lines is a proof
of all N. Proof files are named `<N>-<sha256>.ots`, but `verify` trusts only the hash: it looks for
the line count that gives it.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from datetime import UTC, datetime, timedelta
from itertools import groupby
from pathlib import Path

REPO = "Sherap24/NotADegen"
LEDGER_BRANCH, LEDGER_FILE = "ledger", "forecasts.jsonl"
PROOF_BRANCH, PROOF_DIR = "ledger-proofs", "proofs"
SIGNER = ".github/workflows/public-forecasts.yml"
EXPLORER = "https://blockstream.info/api"  # any server with the Esplora API works
NAME = re.compile(r"\d{6,}-([0-9a-f]{64})\.ots")
MAX_PROOF_BYTES = 64_000
MAX_UPGRADES = 40  # per run, newest first; each one can wait on slow calendar servers
# Bitcoin nodes accept a block time up to two hours ahead of their own clocks, and only require it
# to be later than the median of the previous 11 blocks. Two hours each way is a working margin.
BLOCK_TOLERANCE = timedelta(hours=2)
# Real blocks now need about 79 leading zero bits. Faking one with 72 would take a large mine.
MIN_WORK_BITS = 72
README = f"""# Proofs for the public forecast record

Each `{PROOF_DIR}/<lines>-<sha256>.ots` file is an [OpenTimestamps](https://opentimestamps.org)
proof for the first `<lines>` lines of `{LEDGER_FILE}` on the `{LEDGER_BRANCH}` branch. The hash is
the SHA-256 of those lines. A new file starts as a calendar server's promise. It becomes a Bitcoin
proof some hours later. `docs/public_ledger.md` on the main branch says how to check them.
"""


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE).stdout


def gh(method: str, path: str, body: dict):
    out = subprocess.run(["gh", "api", "-X", method, path, "--input", "-"], check=True,
                         stdout=subprocess.PIPE, input=json.dumps(body).encode()).stdout
    return json.loads(out)


def fetch(remote: str, branch: str, *, full: bool = False) -> str | None:
    """The branch's newest commit, or None if there is no such branch. Other errors stop the run."""
    found = subprocess.run(["git", "ls-remote", "--exit-code", "--heads", remote,
                            f"refs/heads/{branch}"], stdout=subprocess.PIPE)
    if found.returncode == 2:
        return None
    if found.returncode:
        raise SystemExit(f"could not read the {branch} branch; stopping")
    if full:
        shallow = git("rev-parse", "--is-shallow-repository").strip() == b"true"
        depth = ["--unshallow"] if shallow else []
    else:
        depth = ["--depth=1"]
    git("fetch", "-q", *depth, remote, f"refs/heads/{branch}")
    return git("rev-parse", "FETCH_HEAD").decode().strip()


# --- the ledger and the proofs --------------------------------------------------------------------
def versions(ledger: bytes) -> dict[str, int]:
    """SHA-256 of the first N lines -> N, for every N."""
    out, h = {}, hashlib.sha256()
    for n, line in enumerate(ledger.splitlines(keepends=True), 1):
        h.update(line)
        out[h.hexdigest()] = n
    return out


def read_proofs(ref: str | None) -> dict[str, bytes]:
    if ref is None:
        return {}
    names = git("ls-tree", "--name-only", ref, f"{PROOF_DIR}/").decode().splitlines()
    return {n.split("/")[-1]: git("show", f"{ref}:{n}") for n in names}


OTS_MAGIC = b"\x00OpenTimestamps\x00\x00Proof\x00\xbf\x89\xe2\xe8\x84\xe8\x92\x94"
BITCOIN = bytes.fromhex("0588960d73d71901")
PENDING = bytes.fromhex("83dfe30d2ef90c8e")


class _Reader:
    def __init__(self, raw: bytes):
        self.raw, self.at = raw, 0

    def take(self, n: int) -> bytes:
        part = self.raw[self.at:self.at + n]
        if len(part) != n:
            raise ValueError("the proof file is cut short")
        self.at += n
        return part

    def number(self) -> int:
        value = shift = 0
        while True:
            byte = self.take(1)[0]
            value |= (byte & 0x7F) << shift
            if byte < 0x80:
                return value
            shift += 7
            if shift > 63:
                raise ValueError("number too large")

    def bytes(self) -> bytes:
        return self.take(self.number())


def parse_ots(raw: bytes) -> tuple[str, set[tuple[bytes, bytes, bytes]]]:
    """The file hash a proof is for, and its claims as (committed bytes, kind, payload). Replays the
    hash steps, so a claim's bytes really do depend on the file hash. Only what the calendars use is
    supported: SHA-256, append and prepend."""
    if len(raw) > MAX_PROOF_BYTES:
        raise ValueError("the proof file is too large")
    r = _Reader(raw)
    if r.take(len(OTS_MAGIC)) != OTS_MAGIC or r.number() != 1:
        raise ValueError("not an OpenTimestamps proof")
    if r.take(1) != b"\x08":
        raise ValueError("the proof is not for a SHA-256 hash")
    digest = r.take(32)
    claims: set[tuple[bytes, bytes, bytes]] = set()

    def walk(msg: bytes, depth: int) -> None:
        if depth > 200:
            raise ValueError("the proof is too deep")
        more = True
        while more:
            tag = r.take(1)
            more = tag == b"\xff"  # another branch follows this one
            if more:
                tag = r.take(1)
            if tag == b"\x00":
                claims.add((msg, r.take(8), r.bytes()))
            elif tag == b"\x08":
                walk(hashlib.sha256(msg).digest(), depth + 1)
            elif tag in (b"\xf0", b"\xf1"):
                part = r.bytes()
                new = msg + part if tag == b"\xf0" else part + msg
                if not part or len(new) > 4096:
                    raise ValueError("bad step in the proof")
                walk(new, depth + 1)
            else:
                raise ValueError(f"unsupported step 0x{tag.hex()} in the proof")

    walk(digest, 0)
    if r.at != len(raw):
        raise ValueError("extra bytes after the proof")
    return digest.hex(), claims


def blocks(claims: set[tuple[bytes, bytes, bytes]]) -> list[tuple[int, bytes]]:
    """(block height, Merkle root) of each Bitcoin claim."""
    return sorted((_Reader(payload).number(), msg) for msg, kind, payload in claims
                  if kind == BITCOIN)


# --- prepare / commit -----------------------------------------------------------------------------
def prepare(work: Path, remote: str = "origin") -> bool:
    """Write the ledger under ``new/`` if this version has no proof file, and unfinished proofs
    under ``pending/``. True if there is anything to do."""
    for part in ("new", "pending", "out"):
        (work / part).mkdir(parents=True, exist_ok=True)
    ref = fetch(remote, LEDGER_BRANCH)
    if ref is None:
        print("no ledger branch yet")
        return False
    ledger = git("show", f"{ref}:{LEDGER_FILE}")
    if not ledger.endswith(b"\n"):
        raise SystemExit("the ledger does not end with a full line; stopping")
    held = read_proofs(fetch(remote, PROOF_BRANCH))
    digest = hashlib.sha256(ledger).hexdigest()
    new = not any(digest in name for name in held)
    if new:
        lines = len(ledger.splitlines())
        (work / "new" / f"{lines:06d}-{digest}").write_bytes(ledger)
    waiting = [n for n in sorted(held, reverse=True) if not blocks(parse_ots(held[n])[1])]
    for name in waiting[:MAX_UPGRADES]:
        (work / "pending" / name).write_bytes(held[name])
    print(f"ledger {digest[:16]}: {'needs a stamp' if new else 'already stamped'}; "
          f"{len(waiting)} of {len(held)} proofs wait for Bitcoin")
    return new or bool(waiting)


def refusal(name: str, raw: bytes, old: bytes | None, known: dict[str, int]) -> str | None:
    """Why a file is not a proof for a published ledger version, or loses part of a stored one."""
    m = NAME.fullmatch(name)
    if not m:
        return "unexpected file name"
    try:
        digest, claims = parse_ots(raw)
        complete = bool(blocks(claims))
    except ValueError as exc:
        return str(exc)
    if digest != m[1] or known.get(digest) != int(name.split("-")[0]):
        return "does not match a published ledger version"
    if not {kind for _, kind, _ in claims} & {BITCOIN, PENDING}:
        return "has no usable claim"
    if old is not None and not (complete and claims > parse_ots(old)[1]):
        return "is not an upgrade of the stored proof"
    return None


def commit(work: Path, repo: str, remote: str = "origin", *, api=gh) -> str | None:
    """Add the files under ``out/`` as one commit signed by GitHub. They come from a job that ran
    other people's code, so each is checked first. A refused file does not hold up the others, but
    the run then fails. Stored files are never deleted."""
    paths = sorted((work / "out").iterdir()) if (work / "out").is_dir() else []
    if any(p.is_symlink() or not p.is_file() or p.stat().st_size > MAX_PROOF_BYTES
           for p in paths):
        raise SystemExit("unexpected file among the proofs")
    parent = fetch(remote, PROOF_BRANCH)
    held = read_proofs(parent)
    files = {p.name: p.read_bytes() for p in paths}
    files = {n: raw for n, raw in files.items() if held.get(n) != raw}
    if not files:
        print("no new proof")
        return None
    ref = fetch(remote, LEDGER_BRANCH)
    known = versions(git("show", f"{ref}:{LEDGER_FILE}"))
    refused = {n: why for n, raw in files.items() if (why := refusal(n, raw, held.get(n), known))}
    files = {n: raw for n, raw in files.items() if n not in refused}
    for name, why in refused.items():
        print(f"refused {name!r}: {why}")
    new = store(files, held, parent, repo, api) if files else None
    if refused:
        raise SystemExit(f"{len(refused)} files were refused")
    return new


def store(files: dict[str, bytes], held: dict[str, bytes], parent: str | None, repo: str,
          api) -> str:
    added = len(files.keys() - held.keys())
    message = f"Add {added} and complete {len(files) - added} timestamp proofs"
    tree: dict = {"tree": [
        {"path": f"{PROOF_DIR}/{name}", "mode": "100644", "type": "blob",
         "sha": api("POST", f"repos/{repo}/git/blobs",
                    {"content": base64.b64encode(raw).decode(), "encoding": "base64"})["sha"]}
        for name, raw in files.items()]}
    if parent:
        tree["base_tree"] = git("rev-parse", f"{parent}^{{tree}}").decode().strip()
    else:
        tree["tree"].append({"path": "README.md", "mode": "100644", "type": "blob",
                             "content": README})
    made = api("POST", f"repos/{repo}/git/trees", tree)
    # No author, committer or date is given, so GitHub signs and dates the commit itself.
    new = api("POST", f"repos/{repo}/git/commits",
              {"message": message, "tree": made["sha"], "parents": [parent] if parent else []})
    if parent:
        api("PATCH", f"repos/{repo}/git/refs/heads/{PROOF_BRANCH}",
            {"sha": new["sha"], "force": False})
    else:
        api("POST", f"repos/{repo}/git/refs", {"ref": f"refs/heads/{PROOF_BRANCH}",
                                               "sha": new["sha"]})
    print(f"{message}: {new['sha'][:10]}")
    return new["sha"]


# --- verify ---------------------------------------------------------------------------------------
def block_header(height: int, explorer: str = EXPLORER) -> bytes:
    def get(path: str) -> str:
        req = urllib.request.Request(f"{explorer}{path}", headers={"User-Agent": "ledger-proof"})
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            return resp.read(1000).decode("ascii").strip()
    block = get(f"/block-height/{height}")
    if not re.fullmatch("[0-9a-f]{64}", block):
        raise ValueError("unexpected answer from the block explorer")
    return bytes.fromhex(get(f"/block/{block}/header"))


def block_time(root: bytes, header: bytes, *, min_bits: int = MIN_WORK_BITS) -> datetime:
    """The time in a block header, once it is shown to hold this Merkle root and real work."""
    if len(header) != 80:
        raise ValueError("not a block header")
    work = int.from_bytes(hashlib.sha256(hashlib.sha256(header).digest()).digest(), "little")
    if work >> (256 - min_bits):
        raise ValueError("the block header lacks proof of work")
    if header[36:68] != root:
        raise ValueError("the block does not contain this proof")
    return datetime.fromtimestamp(int.from_bytes(header[68:72], "little"), UTC)


def bitcoin_proofs(files: dict[str, bytes], known: dict[str, int], header=block_header, *,
                   min_bits: int = MIN_WORK_BITS
                   ) -> tuple[list[tuple[int, datetime]], list[int], list[str], list[str]]:
    """((lines, block time) of checked proofs, lines of pending ones, problems, not checked)."""
    done, waiting, problems, unchecked = [], [], [], []
    for name, raw in sorted(files.items()):
        try:
            digest, claims = parse_ots(raw)
            claimed = blocks(claims)
        except ValueError as exc:
            problems.append(f"{name}: {exc}")
            continue
        if digest not in known:
            problems.append(f"{name}: no version of the current ledger has this hash, so records "
                            "were changed or removed after it was stamped")
            continue
        if not claimed:
            waiting.append(known[digest])
            continue
        times, bad = [], []
        for height, root in claimed:
            try:
                raw_header = header(height)
            except (OSError, ValueError) as exc:
                unchecked.append(f"{name}: block {height} could not be read ({exc})")
                continue
            try:
                times.append(block_time(root, raw_header, min_bits=min_bits))
            except ValueError as exc:
                bad.append(f"{name}: block {height}: {exc}")
        problems += bad
        if times:
            done.append((known[digest], min(times)))
    return done, waiting, problems, unchecked


def published_sizes(ref: str) -> list[int]:
    """Size of the ledger file in every commit of the branch that changed it, oldest first."""
    shas = git("log", "--reverse", "--first-parent", "--format=%H", ref, "--",
               LEDGER_FILE).decode().split()
    return [int(git("cat-file", "-s", f"{sha}:{LEDGER_FILE}")) for sha in shas]


def attestation_time(path: Path, repo: str) -> datetime | None:
    """When Sigstore first logged an attestation of this file by the forecast workflow, None if
    there is none. The GitHub CLI checks the signature, the workflow and the branch."""
    done = subprocess.run(
        ["gh", "attestation", "verify", str(path), "--repo", repo, "--signer-workflow",
         f"{repo}/{SIGNER}", "--source-ref", "refs/heads/main", "--deny-self-hosted-runners",
         "--format", "json"], capture_output=True, text=True)
    if done.returncode:
        if re.search("no attestations found|HTTP 404", done.stderr, re.I):
            return None
        raise OSError((done.stderr.strip().splitlines() or ["gh failed"])[-1])
    times = [datetime.fromisoformat(t["timestamp"]) for a in json.loads(done.stdout)
             for t in a["verificationResult"]["verifiedTimestamps"]]
    return min(times).astimezone(UTC) if times else None


def attested(ledger: bytes, sizes: list[int], known: dict[str, int], repo: str,
             lookup=attestation_time) -> tuple[list[tuple[int, datetime]], list[str]]:
    """((lines, logged time) of attested versions, not checked)."""
    done, unchecked = [], []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / LEDGER_FILE
        for size in sorted(set(sizes)):
            path.write_bytes(ledger[:size])
            lines = known.get(hashlib.sha256(ledger[:size]).hexdigest())
            if lines is None:
                continue  # public_ledger.py verify reports a rewritten branch
            try:
                at = lookup(path, repo)
            except (OSError, ValueError, KeyError) as exc:
                unchecked.append(f"attestation of the first {lines} lines: {exc}")
                if len(unchecked) == 3 and not done:
                    unchecked.append("later attestations: stopped after three failures")
                    break
                continue
            if at:
                done.append((lines, at))
    return done, unchecked


def earliest(proofs: list[tuple[int, datetime]], n: int) -> list[datetime | None]:
    """For each of n lines, the earliest time among the proofs that cover it."""
    out: list[datetime | None] = [None] * n
    for lines, at in proofs:
        for i in range(min(lines, n)):
            if out[i] is None or at < out[i]:
                out[i] = at
    return out


def verdict(at: datetime | None, kickoff: datetime, tolerance: timedelta) -> str:
    if at is None:
        return "none"
    if at + tolerance < kickoff:
        return "before kickoff"
    return "too close to say" if at - tolerance < kickoff else "after kickoff"


def report(records: list[dict], log: list[tuple[int, datetime]],
           chain: list[tuple[int, datetime]], waiting: list[int]) -> list[dict]:
    """One row per record: the earliest proof of each kind and what it shows."""
    logged, mined = earliest(log, len(records)), earliest(chain, len(records))
    rows = []
    for i, r in enumerate(records):
        kickoff = datetime.fromisoformat(r["kickoff_utc"])
        sigstore = verdict(logged[i], kickoff, timedelta(0))
        bitcoin = verdict(mined[i], kickoff, BLOCK_TOLERANCE)
        if bitcoin == "none" and any(n > i for n in waiting):
            bitcoin = "pending"
        rows.append({"seq": r["seq"], "match": f"{r['home']} v {r['away']}",
                     "horizon": r["horizon"], "kickoff": kickoff,
                     "sigstore_at": logged[i], "sigstore": sigstore,
                     "bitcoin_at": mined[i], "bitcoin": bitcoin,
                     "proven": "before kickoff" in (sigstore, bitcoin)})
    return rows


def show(rows: list[dict]) -> None:
    def cell(at: datetime | None, result: str, approx: str = "") -> str:
        return f"{approx}{at:%Y-%m-%d %H:%M} ({result})" if at else result

    print("Times are UTC. Bitcoin times are approximate: allow two hours either way.")
    def key(r: dict) -> tuple:
        return (r["kickoff"], r["match"], r["horizon"], cell(r["sigstore_at"], r["sigstore"]),
                cell(r["bitcoin_at"], r["bitcoin"]))

    for _, group in groupby(sorted(rows, key=key), key=key):
        g = list(group)
        r = g[0]
        print(f"{r['match']}, {r['horizon']}, kickoff {r['kickoff']:%Y-%m-%d %H:%M}, "
              f"{len(g)} records: attestation "
              f"{cell(r['sigstore_at'], r['sigstore'])}; Bitcoin "
              f"{cell(r['bitcoin_at'], r['bitcoin'], 'about ')}")


def verify(repo: str, explorer: str = EXPLORER) -> int:
    remote = f"https://github.com/{repo}.git"
    ref = fetch(remote, LEDGER_BRANCH, full=True)
    if ref is None:
        raise SystemExit("no ledger branch")
    ledger, sizes = git("show", f"{ref}:{LEDGER_FILE}"), published_sizes(ref)
    known = versions(ledger)
    records = [json.loads(line) for line in ledger.splitlines()]
    headers: dict[int, bytes] = {}

    def header(height: int) -> bytes:
        if height not in headers:
            headers[height] = block_header(height, explorer)
        return headers[height]

    chain, waiting, problems, unchecked = bitcoin_proofs(
        read_proofs(fetch(remote, PROOF_BRANCH, full=True)), known, header)
    log, missed = attested(ledger, sizes, known, repo)
    rows = report(records, log, chain, waiting)
    show(rows)
    for p in problems:
        print("PROBLEM", p)
    for u in unchecked + missed:
        print("NOT CHECKED", u)
    proven = sum(r["proven"] for r in rows)
    print(f"{proven} of {len(rows)} records have outside proof from before kickoff. The rest are "
          "not shown to be late: they only lack this proof. Also run public_ledger.py verify.")
    return 1 if problems else 2 if unchecked or missed else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["prepare", "commit", "verify"])
    ap.add_argument("--dir", type=Path, default=Path("build/ledger_proof"))
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", REPO))
    ap.add_argument("--explorer", default=EXPLORER, help="block explorer with the Esplora API")
    args = ap.parse_args(argv)
    if args.command == "prepare":
        work = prepare(args.dir)
        if out := os.environ.get("GITHUB_OUTPUT"):
            with open(out, "a", encoding="utf-8") as fh:
                fh.write(f"work={'true' if work else ''}\n")
    elif args.command == "commit":
        commit(args.dir, args.repo)
    else:
        return verify(args.repo, args.explorer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
