"""Stable internal identifiers.

IDs are deterministic UUIDv5 values derived from a canonical key, prefixed by entity type,
so the same entity always gets the same ID on every rebuild. Provider names never become IDs
directly: they are resolved through ``provider_mapping``.
"""

from __future__ import annotations

import re
import unicodedata
import uuid

from notadegen.schema import ENTITY_TYPES

NAMESPACE = uuid.UUID("5b1d3c1e-6f0a-4c33-9d4e-6e6f74616465")  # fixed forever


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def make_id(entity_type: str, canonical_key: str) -> str:
    if entity_type not in ENTITY_TYPES:
        raise ValueError(f"unknown entity type: {entity_type}")
    if not canonical_key.strip():
        raise ValueError("canonical key must not be empty")
    return f"{entity_type}:{uuid.uuid5(NAMESPACE, f'{entity_type}|{canonical_key}')}"


def fixture_key(competition_id: str, season_id: str, home_team_id: str, away_team_id: str,
                round_label: str | None = None) -> str:
    """Canonical fixture key. Independent of date so a postponed match keeps its ID."""
    return "|".join([competition_id, season_id, home_team_id, away_team_id, round_label or ""])
