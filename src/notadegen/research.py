"""Structured research evidence: injuries, suspensions, lineups and tactical notes.

Research items are imported manually (for example source-linked notes prepared with ChatGPT or
by hand) from a JSON or CSV file in the documented template (docs/research_import.md). They are
validated, given a content-derived id and appended to ``<data>/research/evidence.jsonl``.

Rules enforced here:
* Every item needs a source URL (http/https) and a source name. No source, no import.
* Timestamps are timezone-aware and normalised to UTC; ``published_at_utc`` may be unknown and is
  then shown as unknown, never filled in. Nothing may be published after it was retrieved, and
  nothing may be retrieved in the future.
* ``status`` separates ``confirmed`` (official club/league statement or the official team sheet)
  from ``reported`` (credible media) and ``unverified`` (anything else). The importer never
  upgrades a status.
* Evidence is qualitative context for the reader. It is **not** a model input: the forecasting
  code never reads this store, and every item carries ``model_input: false``.
* The store is append-only. Re-importing an identical item is a no-op; a changed claim is a new
  item (e.g. "doubtful" later "ruled out"), so the history stays visible.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd

from notadegen.timeutil import utc_now

CATEGORIES = ("injury", "suspension", "lineup", "tactical", "manager", "other")
STATUSES = ("confirmed", "reported", "unverified")
REQUIRED = ("fixture_date", "team", "category", "status", "claim", "source_url", "source_name",
            "retrieved_at_utc")
OPTIONAL = ("home", "away", "player", "published_at_utc", "collected_by", "notes",
            "expected_return")
FIELDS = REQUIRED + OPTIONAL
# Structured availability fields (optional; used only by the labelled availability scenario in
# ``notadegen.absences``, never by the frozen models or the ledger). They enter an item's id only
# when filled, so ids of items imported before these fields existed are unchanged.
AVAILABILITY = ("out", "doubtful", "available")
POSITIONS = ("GK", "DEF", "MID", "FWD")
STRUCTURED = ("availability", "position", "season_starts", "team_matches_played",
              "stats_source_url")
ALL_FIELDS = FIELDS + STRUCTURED


class EvidenceError(ValueError):
    pass


def _ts(value, field: str) -> str | None:
    if value in (None, "", "unknown"):
        return None
    try:
        ts = pd.Timestamp(value)
    except (ValueError, TypeError) as exc:
        raise EvidenceError(f"{field}: not a timestamp: {value!r}") from exc
    if ts.tzinfo is None:
        raise EvidenceError(f"{field}: timestamp needs a timezone (e.g. 2026-12-09T18:00Z)")
    return ts.tz_convert("UTC").isoformat()


def validate_item(raw: dict, now: datetime | None = None) -> dict:
    now = now or utc_now()
    item = {k: (str(raw[k]).strip() if raw.get(k) not in (None, "") else None)
            for k in ALL_FIELDS}
    missing = [k for k in REQUIRED if not item.get(k)]
    if missing:
        raise EvidenceError(f"missing required fields: {missing}")
    if item["category"] not in CATEGORIES:
        raise EvidenceError(f"category must be one of {CATEGORIES}")
    if item["status"] not in STATUSES:
        raise EvidenceError(f"status must be one of {STATUSES}")
    u = urlparse(item["source_url"])
    if u.scheme not in ("http", "https") or not u.netloc:
        raise EvidenceError("source_url must be an http(s) link to the source")
    try:
        item["fixture_date"] = pd.Timestamp(item["fixture_date"]).date().isoformat()
    except (ValueError, TypeError) as exc:
        raise EvidenceError("fixture_date must be YYYY-MM-DD") from exc
    item["retrieved_at_utc"] = _ts(item["retrieved_at_utc"], "retrieved_at_utc")
    item["published_at_utc"] = _ts(item["published_at_utc"], "published_at_utc")
    if pd.Timestamp(item["retrieved_at_utc"]) > pd.Timestamp(now):
        raise EvidenceError("retrieved_at_utc is in the future")
    if item["published_at_utc"] and item["published_at_utc"] > item["retrieved_at_utc"]:
        raise EvidenceError("published_at_utc is after retrieved_at_utc")
    if len(item["claim"]) > 1000:
        raise EvidenceError("claim longer than 1000 characters; summarise and link the source")
    item["collected_by"] = item["collected_by"] or "manual"
    _validate_structured(item)
    keyed = {k: item[k] for k in FIELDS}
    keyed.update({k: item[k] for k in STRUCTURED if item[k] is not None})
    body = json.dumps(keyed, sort_keys=True)
    item["evidence_id"] = hashlib.sha256(body.encode()).hexdigest()[:16]
    item["model_input"] = False
    return item


def _validate_structured(item: dict) -> None:
    if item["availability"] is not None:
        item["availability"] = item["availability"].lower()
        if item["availability"] not in AVAILABILITY:
            raise EvidenceError(f"availability must be one of {AVAILABILITY}")
        if item["category"] not in ("injury", "suspension", "other"):
            raise EvidenceError("availability applies to injury, suspension or other items")
        if not item["player"]:
            raise EvidenceError("availability needs the player's name")
    if item["position"] is not None:
        item["position"] = item["position"].upper()
        if item["position"] not in POSITIONS:
            raise EvidenceError(f"position must be one of {POSITIONS}")
    for k in ("season_starts", "team_matches_played"):
        if item[k] is not None:
            try:
                n = int(float(item[k]))
            except ValueError as exc:
                raise EvidenceError(f"{k} must be a whole number") from exc
            if n < 0 or n != float(item[k]):
                raise EvidenceError(f"{k} must be a whole number >= 0")
            item[k] = n
    s, m = item["season_starts"], item["team_matches_played"]
    if (s is None) != (m is None):
        raise EvidenceError("give season_starts and team_matches_played together")
    if s is not None and (m == 0 or s > m):
        raise EvidenceError("season_starts must be <= team_matches_played (> 0)")
    if item["stats_source_url"] is not None:
        u = urlparse(item["stats_source_url"])
        if u.scheme not in ("http", "https") or not u.netloc:
            raise EvidenceError("stats_source_url must be an http(s) link")
    elif s is not None:
        raise EvidenceError("season_starts needs stats_source_url (where the count was read)")


def parse_file(path: Path) -> list[dict]:
    text = Path(path).read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".json":
        data = json.loads(text)
        items = data.get("items", data) if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise EvidenceError("JSON must be a list of items or {\"items\": [...]}")
        return items
    if path.suffix.lower() == ".csv":
        return list(csv.DictReader(io.StringIO(text)))
    raise EvidenceError("use a .json or .csv file")


@dataclass
class EvidenceStore:
    path: Path

    def __post_init__(self):
        self.path = Path(self.path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def items(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(x) for x in self.path.read_text(encoding="utf-8").splitlines()
                if x.strip()]

    def import_items(self, raw_items: list[dict], *, source_file: str,
                     now: datetime | None = None) -> dict:
        """Validate all items first; import nothing if any is invalid (all-or-nothing)."""
        now = now or utc_now()
        errors, valid = [], []
        for i, raw in enumerate(raw_items, 1):
            try:
                valid.append(validate_item(raw, now))
            except EvidenceError as exc:
                errors.append(f"item {i}: {exc}")
        if errors:
            return {"imported": 0, "duplicates": 0, "errors": errors}
        have = {x["evidence_id"] for x in self.items()}
        new = [v for v in valid if v["evidence_id"] not in have]
        with self.path.open("a", encoding="utf-8", newline="\n") as fh:
            for v in new:
                v["imported_at_utc"] = now.isoformat()
                v["import_file"] = Path(source_file).name
                fh.write(json.dumps(v, sort_keys=True) + "\n")
        return {"imported": len(new), "duplicates": len(valid) - len(new), "errors": []}

    def frame(self) -> pd.DataFrame:
        items = self.items()
        cols = ["evidence_id", *ALL_FIELDS, "imported_at_utc", "import_file", "model_input"]
        return pd.DataFrame(items, columns=cols)

    def for_fixture(self, home: str, away: str, date: str, *, window_days: int = 3
                    ) -> pd.DataFrame:
        """Items about either team dated within ``window_days`` of the fixture date."""
        f = self.frame()
        if f.empty:
            return f
        teams = {_norm(home), _norm(away)}
        d = pd.Timestamp(date)
        near = (pd.to_datetime(f["fixture_date"]) - d).abs() <= pd.Timedelta(days=window_days)
        return f[near & f["team"].map(_norm).isin(teams)].sort_values(
            ["status", "team", "category"]).reset_index(drop=True)


def _norm(name: str) -> str:
    from notadegen.ids import slugify
    from notadegen.ingest.openfootball import normalize_team_name
    return slugify(normalize_team_name(str(name))[0])


TEMPLATE = [{
    "fixture_date": "2026-12-13", "home": "Example Home FC", "away": "Example Away FC",
    "team": "Example Home FC", "player": "Player Name", "category": "injury",
    "status": "reported", "claim": "Hamstring injury; manager said he is doubtful for Saturday.",
    "expected_return": "unknown", "source_url": "https://example.com/article",
    "source_name": "Example outlet", "published_at_utc": "2026-12-11T09:30:00Z",
    "retrieved_at_utc": "2026-12-11T12:00:00Z", "collected_by": "ChatGPT research (manual)",
    "notes": "TEMPLATE ROW - replace every value; invented example, not a real report.",
}]
