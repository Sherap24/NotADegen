"""Immutable raw snapshot store with temporal metadata.

Every byte we ever parse is first saved here, content-addressed by sha256, with the time it was
observed and (when known) the time it was published and the time of the event it describes.
Historical evaluations select inputs with ``available_as_of`` so a forecast can only see data
that was demonstrably observed before its forecast time.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from notadegen.timeutil import require_utc


@dataclass(frozen=True)
class Snapshot:
    snapshot_id: str
    source_url: str
    observed_at_utc: datetime
    bytes: int
    raw_path: str
    published_at_utc: datetime | None = None
    event_time_utc: datetime | None = None
    content_type: str | None = None
    is_synthetic: bool = False

    def to_json(self) -> str:
        d = asdict(self)
        for k, v in d.items():
            if isinstance(v, datetime):
                d[k] = v.isoformat()
        return json.dumps(d, sort_keys=True)

    @classmethod
    def from_json(cls, line: str) -> Snapshot:
        d = json.loads(line)
        for k in ("observed_at_utc", "published_at_utc", "event_time_utc"):
            if d.get(k):
                d[k] = datetime.fromisoformat(d[k])
        return cls(**d)


class SnapshotStore:
    MANIFEST = "manifest.jsonl"

    def __init__(self, data_dir: Path | str):
        self.root = Path(data_dir) / "raw"
        self.root.mkdir(parents=True, exist_ok=True)

    @property
    def manifest_path(self) -> Path:
        return self.root / self.MANIFEST

    def save(
        self,
        content: bytes,
        source_url: str,
        observed_at_utc: datetime,
        *,
        published_at_utc: datetime | None = None,
        event_time_utc: datetime | None = None,
        content_type: str | None = None,
        is_synthetic: bool = False,
    ) -> Snapshot:
        sha = hashlib.sha256(content).hexdigest()
        host = urlparse(source_url).netloc or "local"
        rel = Path(host) / sha[:2] / sha
        path = self.root / rel
        if path.exists():
            if path.read_bytes() != content:  # pragma: no cover - would need a sha256 collision
                raise RuntimeError(f"snapshot {sha} exists with different content")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            path.chmod(0o444)  # raw files are immutable
        snap = Snapshot(
            snapshot_id=sha,
            source_url=source_url,
            observed_at_utc=require_utc(observed_at_utc),
            bytes=len(content),
            raw_path=rel.as_posix(),  # same on every OS, so hashes match across machines
            published_at_utc=require_utc(published_at_utc) if published_at_utc else None,
            event_time_utc=require_utc(event_time_utc) if event_time_utc else None,
            content_type=content_type,
            is_synthetic=is_synthetic,
        )
        with self.manifest_path.open("a", encoding="utf-8") as fh:
            fh.write(snap.to_json() + "\n")
        return snap

    def read(self, snap: Snapshot) -> bytes:
        content = (self.root / snap.raw_path).read_bytes()
        if hashlib.sha256(content).hexdigest() != snap.snapshot_id:
            raise RuntimeError(f"snapshot {snap.snapshot_id} failed its hash check")
        return content

    def list(self) -> list[Snapshot]:
        if not self.manifest_path.exists():
            return []
        lines = self.manifest_path.read_text(encoding="utf-8").splitlines()
        return [Snapshot.from_json(line) for line in lines if line.strip()]


def available_as_of(snapshots: Iterable[Snapshot], forecast_time_utc: datetime) -> list[Snapshot]:
    """Snapshots a forecast made at ``forecast_time_utc`` is allowed to use.

    A snapshot counts only if it was observed strictly before the forecast time. Publication time
    alone is not enough: we must have actually held the data.
    """
    cutoff = require_utc(forecast_time_utc)
    return [s for s in snapshots if s.observed_at_utc < cutoff]


class LookaheadError(AssertionError):
    pass


def assert_no_lookahead(snapshots: Iterable[Snapshot], forecast_time_utc: datetime) -> None:
    cutoff = require_utc(forecast_time_utc)
    late = [s.snapshot_id[:12] for s in snapshots if s.observed_at_utc >= cutoff]
    if late:
        raise LookaheadError(f"inputs observed at or after forecast time: {late}")
