"""Canonical, competition-agnostic data model.

Every table is declared once here. DuckDB DDL and the schema tests are generated from these
declarations, and docs/schema.md documents them (a test checks the two stay in sync).

Conventions
-----------
* Internal IDs are stable strings such as ``team:3f2a...`` (see ``notadegen.ids``).
* All timestamps are UTC (``TIMESTAMPTZ``). Local times are kept only as source evidence.
* Missing values are NULL; where it matters, a ``*_missing_reason`` column says why.
* Fact tables carry provenance columns (``PROVENANCE``).
"""

from __future__ import annotations

from dataclasses import dataclass

SCHEMA_VERSION = "0.2.0"


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    nullable: bool = True
    doc: str = ""


@dataclass(frozen=True)
class Table:
    name: str
    doc: str
    columns: tuple[Column, ...]
    primary_key: tuple[str, ...]
    provenance: bool = True

    def all_columns(self) -> tuple[Column, ...]:
        return self.columns + (PROVENANCE if self.provenance else ())


def C(name: str, type_: str, nullable: bool = True, doc: str = "") -> Column:  # noqa: N802
    return Column(name, type_, nullable, doc)


PROVENANCE: tuple[Column, ...] = (
    C("source", "VARCHAR", False, "Provider key, e.g. 'football-data.co.uk', 'openfootball'."),
    C("snapshot_id", "VARCHAR", True, "Raw snapshot the row was parsed from (NULL if derived)."),
    C("retrieved_at_utc", "TIMESTAMPTZ", False, "When the source data was observed."),
    C("schema_version", "VARCHAR", False, "SCHEMA_VERSION used when the row was written."),
)

FIXTURE_STATUSES = ("scheduled", "played", "postponed", "abandoned", "cancelled", "awarded")
RESULT_PHASES = ("HT", "FT", "AET", "PEN")
QUOTE_TYPES = ("opening", "pre_closing", "closing", "unknown")
ENTITY_TYPES = ("competition", "season", "team", "player", "fixture")

TABLES: tuple[Table, ...] = (
    Table(
        "competition",
        "A competition independent of season (EPL, UCL, ...).",
        (
            C("competition_id", "VARCHAR", False),
            C("name", "VARCHAR", False),
            C("country", "VARCHAR", True, "ISO 3166 alpha-3 or NULL for international."),
            C("kind", "VARCHAR", False, "'league' | 'cup' | 'international_club'."),
            C("gender", "VARCHAR", False, "'men' | 'women'."),
        ),
        ("competition_id",),
        provenance=False,
    ),
    Table(
        "season",
        "One edition of a competition.",
        (
            C("season_id", "VARCHAR", False),
            C("competition_id", "VARCHAR", False),
            C("label", "VARCHAR", False, "e.g. '2024/25'."),
            C("start_date", "DATE"),
            C("end_date", "DATE"),
            C("format", "VARCHAR", True, "e.g. 'double_round_robin', 'league_phase_36'."),
        ),
        ("season_id",),
        provenance=False,
    ),
    Table(
        "team",
        "A club, stable across renames.",
        (
            C("team_id", "VARCHAR", False),
            C("canonical_name", "VARCHAR", False),
            C("country", "VARCHAR"),
        ),
        ("team_id",),
        provenance=False,
    ),
    Table(
        "player",
        "A player, stable across transfers.",
        (
            C("player_id", "VARCHAR", False),
            C("canonical_name", "VARCHAR", False),
            C("birth_date", "DATE"),
        ),
        ("player_id",),
        provenance=False,
    ),
    Table(
        "provider_mapping",
        "Links each internal ID to every provider's own key or label.",
        (
            C("entity_type", "VARCHAR", False, "One of ENTITY_TYPES."),
            C("internal_id", "VARCHAR", False),
            C("provider", "VARCHAR", False),
            C("provider_key", "VARCHAR", False, "Provider's ID or exact name string."),
            C("valid_from", "DATE", True, "First date the mapping applies (renames)."),
            C("valid_to", "DATE"),
        ),
        ("entity_type", "provider", "provider_key"),
        provenance=False,
    ),
    Table(
        "fixture",
        "A scheduled or played match.",
        (
            C("fixture_id", "VARCHAR", False),
            C("competition_id", "VARCHAR", False),
            C("season_id", "VARCHAR", False),
            C("stage", "VARCHAR", True, "e.g. 'regular_season', 'league_phase', 'round_of_16'."),
            C("round", "VARCHAR", True, "Provider round label, e.g. 'Matchday 1'."),
            C("leg", "INTEGER", True, "1 or 2 for two-legged ties, else NULL."),
            C("home_team_id", "VARCHAR", False),
            C("away_team_id", "VARCHAR", False),
            C("neutral_venue", "BOOLEAN", False),
            C("kickoff_utc", "TIMESTAMPTZ", True, "NULL if only the date is known."),
            C("kickoff_date_local", "DATE", False),
            C("kickoff_time_local", "VARCHAR", True, "Source string, e.g. '20:00'."),
            C("kickoff_tz", "VARCHAR", True, "IANA zone assumed for the local time."),
            C("kickoff_time_known", "BOOLEAN", False),
            C("status", "VARCHAR", False, "One of FIXTURE_STATUSES."),
            C("original_date_local", "DATE", True, "Set when a postponed fixture was moved."),
        ),
        ("fixture_id", "source"),
    ),
    Table(
        "result",
        "Score by phase. FT is regulation time (90' + stoppage); AET is the cumulative score "
        "after extra time; PEN is the shoot-out alone.",
        (
            C("fixture_id", "VARCHAR", False),
            C("phase", "VARCHAR", False, "One of RESULT_PHASES."),
            C("home_goals", "INTEGER", False),
            C("away_goals", "INTEGER", False),
        ),
        ("fixture_id", "phase", "source"),
    ),
    Table(
        "team_match_stat",
        "Long-format team statistics (shots, corners, cards, xG ...). Extensible without "
        "schema changes.",
        (
            C("fixture_id", "VARCHAR", False),
            C("team_id", "VARCHAR", False),
            C("stat", "VARCHAR", False, "e.g. 'shots', 'shots_on_target', 'corners', 'yellow'."),
            C("phase", "VARCHAR", False, "Usually 'FT'."),
            C("value", "DOUBLE", True),
            C("missing_reason", "VARCHAR"),
        ),
        ("fixture_id", "team_id", "stat", "phase", "source"),
    ),
    Table(
        "player_appearance",
        "Who played and for how long (M6 research; empty until a licensed source exists).",
        (
            C("fixture_id", "VARCHAR", False),
            C("player_id", "VARCHAR", False),
            C("team_id", "VARCHAR", False),
            C("started", "BOOLEAN"),
            C("minute_on", "INTEGER"),
            C("minute_off", "INTEGER"),
        ),
        ("fixture_id", "player_id", "source"),
    ),
    Table(
        "player_event",
        "Goals, assists, cards and other player events (M6 research).",
        (
            C("event_id", "VARCHAR", False),
            C("fixture_id", "VARCHAR", False),
            C("player_id", "VARCHAR"),
            C("team_id", "VARCHAR", False),
            C("event_type", "VARCHAR", False, "e.g. 'goal', 'own_goal', 'assist', 'yellow'."),
            C("minute", "INTEGER"),
            C("added_minute", "INTEGER"),
            C("phase", "VARCHAR", False),
        ),
        ("event_id", "source"),
    ),
    Table(
        "odds_quote",
        "A bookmaker price as published by an odds source. Benchmark only, never a feature.",
        (
            C("quote_id", "VARCHAR", False, "Hash of fixture, bookmaker, market, selection, "
              "line, quote_type and source."),
            C("fixture_id", "VARCHAR", False),
            C("bookmaker", "VARCHAR", False, "e.g. 'pinnacle', 'bet365', 'market_avg'."),
            C("market", "VARCHAR", False, "e.g. '1x2', 'total_goals', 'asian_handicap'."),
            C("selection", "VARCHAR", False, "e.g. 'home', 'draw', 'over'."),
            C("line", "DOUBLE", True, "e.g. 2.5 for totals; NULL for 1x2."),
            C("price_decimal", "DOUBLE", False),
            C("quote_type", "VARCHAR", False, "One of QUOTE_TYPES."),
            C("quoted_at_utc", "TIMESTAMPTZ", True, "NULL when the source gives no time."),
        ),
        ("quote_id",),
    ),
    Table(
        "market_price",
        "Read-only observation of a prediction-market price (paper-only comparison).",
        (
            C("venue", "VARCHAR", False, "e.g. 'kalshi'."),
            C("market_ticker", "VARCHAR", False),
            C("fixture_id", "VARCHAR"),
            C("selection", "VARCHAR", False),
            C("yes_bid", "DOUBLE"),
            C("yes_ask", "DOUBLE"),
            C("last_price", "DOUBLE"),
            C("volume", "DOUBLE"),
            C("observed_at_utc", "TIMESTAMPTZ", False),
        ),
        ("venue", "market_ticker", "observed_at_utc"),
    ),
    Table(
        "snapshot",
        "One immutable raw file as retrieved. The anchor for all provenance.",
        (
            C("snapshot_id", "VARCHAR", False, "sha256 of the raw bytes."),
            C("source_url", "VARCHAR", False),
            C("observed_at_utc", "TIMESTAMPTZ", False, "Retrieval time."),
            C("published_at_utc", "TIMESTAMPTZ", True, "Source publication time if stated."),
            C("event_time_utc", "TIMESTAMPTZ", True, "Time of the thing described, if any."),
            C("bytes", "BIGINT", False),
            C("raw_path", "VARCHAR", False, "Path relative to the data directory."),
            C("content_type", "VARCHAR"),
            C("is_synthetic", "BOOLEAN", False),
        ),
        ("snapshot_id",),
        provenance=False,
    ),
    Table(
        "news_item",
        "Team news or injury note with timing and uncertainty. Display only until validated.",
        (
            C("item_id", "VARCHAR", False),
            C("url", "VARCHAR", False),
            C("published_at_utc", "TIMESTAMPTZ"),
            C("event_time_utc", "TIMESTAMPTZ"),
            C("team_id", "VARCHAR"),
            C("player_id", "VARCHAR"),
            C("summary", "VARCHAR", False),
            C("uncertainty", "VARCHAR", False, "'confirmed' | 'reported' | 'speculative'."),
        ),
        ("item_id", "source"),
    ),
    Table(
        "data_issue",
        "A data-quality finding from validation or cross-source reconciliation. Deterministic: "
        "a rebuild from the same snapshots yields the same issues.",
        (
            C("issue_id", "VARCHAR", False, "Hash of check, fixture, season and detail."),
            C("check_name", "VARCHAR", False, "e.g. 'reconcile_ft', 'league_pairs', 'ht_missing'."),
            C("severity", "VARCHAR", False, "'error' (row excluded) | 'warning' | 'info'."),
            C("season_id", "VARCHAR"),
            C("fixture_id", "VARCHAR"),
            C("detail", "VARCHAR", False),
        ),
        ("issue_id",),
        provenance=False,
    ),
    Table(
        "ingest_run",
        "One pipeline build: which snapshots went in and the hashes of what came out.",
        (
            C("run_id", "VARCHAR", False),
            C("started_at_utc", "TIMESTAMPTZ", False),
            C("snapshot_ids", "VARCHAR", False, "JSON list of input snapshot IDs."),
            C("source_refs", "VARCHAR", False, "JSON: source repository -> commit used."),
            C("content_hash", "VARCHAR", False, "Hash of all canonical tables, excluding "
              "retrieval times; identical across machines for the same source files."),
            C("table_hashes", "VARCHAR", False, "JSON: table -> content hash."),
            C("code_version", "VARCHAR", False),
        ),
        ("run_id",),
        provenance=False,
    ),
    Table(
        "forecast",
        "A frozen probability produced before kickoff.",
        (
            C("forecast_id", "VARCHAR", False),
            C("fixture_id", "VARCHAR", False),
            C("model_id", "VARCHAR", False),
            C("model_version", "VARCHAR", False),
            C("config_hash", "VARCHAR", False),
            C("data_hash", "VARCHAR", False, "Hash of the input snapshots used."),
            C("forecast_time_utc", "TIMESTAMPTZ", False, "Information cut-off."),
            C("horizon", "VARCHAR", False, "e.g. 'T-24h'."),
            C("market", "VARCHAR", False),
            C("selection", "VARCHAR", False),
            C("line", "DOUBLE"),
            C("probability", "DOUBLE", True, "NULL when abstained."),
            C("abstained", "BOOLEAN", False),
            C("abstain_reason", "VARCHAR"),
        ),
        ("forecast_id",),
        provenance=False,
    ),
)

TABLES_BY_NAME = {t.name: t for t in TABLES}


def ddl(table: Table) -> str:
    cols = [
        f"    {c.name} {c.type}{'' if c.nullable else ' NOT NULL'}" for c in table.all_columns()
    ]
    cols.append(f"    PRIMARY KEY ({', '.join(table.primary_key)})")
    return f"CREATE TABLE IF NOT EXISTS {table.name} (\n" + ",\n".join(cols) + "\n);"


def all_ddl() -> str:
    return "\n\n".join(ddl(t) for t in TABLES)
