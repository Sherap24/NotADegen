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


# --- Synthetic league helpers (invented data; for testing code paths only) -------------------
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from notadegen.availability import RETRO_V1  # noqa: E402


def make_synthetic_league(n_teams: int = 6, seasons: int = 3, seed: int = 7) -> pd.DataFrame:
    """Double round-robin seasons with Poisson scores from known team strengths."""
    rng = np.random.default_rng(seed)
    teams = [f"team:{i:02d}" for i in range(n_teams)]
    attack = np.linspace(-0.4, 0.4, n_teams)
    rows = []
    for s in range(seasons):
        label = f"{2030 + s}/{str(2031 + s)[2:]}"
        start = pd.Timestamp(f"{2030 + s}-08-10 15:00", tz="UTC")
        pairs = [(h, a) for h in range(n_teams) for a in range(n_teams) if h != a]
        rng.shuffle(pairs)
        for k, (h, a) in enumerate(pairs):
            ko = start + pd.Timedelta(days=3 * k)
            lh = np.exp(0.25 + 0.2 + attack[h] - attack[a])
            la = np.exp(0.25 + attack[a] - attack[h])
            rows.append({
                "fixture_id": f"fixture:{s}-{h}-{a}", "season": label, "season_id": label,
                "kickoff_utc": ko, "kickoff_date_local": ko.date(), "kickoff_time_known": True,
                "kickoff_tz": "Europe/London", "home_team_id": teams[h], "away_team_id": teams[a],
                "home": teams[h], "away": teams[a], "status": "played",
                "fthg": float(rng.poisson(lh)), "ftag": float(rng.poisson(la)),
            })
    df = pd.DataFrame(rows)
    df["result_available_utc"] = [
        RETRO_V1.result_available_at(k.to_pydatetime(), d, "Europe/London")
        for k, d in zip(df["kickoff_utc"], df["kickoff_date_local"], strict=True)]
    df["result_available_utc"] = pd.to_datetime(df["result_available_utc"], utc=True)
    return df.sort_values("kickoff_utc").reset_index(drop=True)


@pytest.fixture
def synthetic_league() -> pd.DataFrame:
    return make_synthetic_league(n_teams=8, seasons=3)


@pytest.fixture(autouse=True)
def _isolated_data_environment(monkeypatch):
    """Keep synthetic checks isolated from the caller's data, backups and credentials."""
    for name in ("NOTADEGEN_DATA_DIR", "NOTADEGEN_BACKUP_DIR", "FOOTBALL_DATA_ORG_API_KEY"):
        monkeypatch.delenv(name, raising=False)
