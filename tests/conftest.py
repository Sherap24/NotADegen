from datetime import UTC, datetime
from pathlib import Path

import pytest

from notadegen.snapshots import SnapshotStore

FIXTURES = Path(__file__).parent / "fixtures" / "synthetic"


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture
def store(tmp_path) -> SnapshotStore:
    return SnapshotStore(tmp_path / "data")


@pytest.fixture
def t0() -> datetime:
    return datetime(2030, 8, 1, 12, 0, tzinfo=UTC)
