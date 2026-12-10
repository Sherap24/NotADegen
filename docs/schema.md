# Canonical schema (version 0.2.0)

Generated from `src/notadegen/schema.py` by `scripts/gen_schema_doc.py`. Do not edit by hand.

## Principles

- **Competition-agnostic.** Nothing in the model names a competition. EPL is the first loader, not
  a special case; UCL and other leagues reuse every table.
- **Stable internal IDs.** `<entity>:<uuid5>` derived from a canonical key (`notadegen.ids`).
  Provider names and IDs never act as keys; they live in `provider_mapping`, which also absorbs
  renames (openfootball spells the same club differently across seasons).
- **UTC everywhere.** Every `*_utc` column is `TIMESTAMPTZ` and the DuckDB session runs in UTC.
  Local kickoff date, time string and assumed IANA zone are kept as evidence. Unknown kickoff
  time means `kickoff_utc` is NULL and `kickoff_time_known` is false, never midnight.
- **Provenance on every fact row:** `source`, `snapshot_id`, `retrieved_at_utc`, `schema_version`.
  `snapshot_id` points at the immutable raw file (sha256) it was parsed from.
- **Fixture status** is one of `scheduled`, `played`, `postponed`, `abandoned`, `cancelled`, `awarded`.
  A postponed match keeps its `fixture_id` (the key excludes the date) and records
  `original_date_local`.
- **Result phases** are kept apart: `HT`, `FT`, `AET`, `PEN`. `FT` is
  regulation time and is the forecasting target; `AET` is the cumulative score after extra time;
  `PEN` is the shoot-out alone. Shoot-outs are validated (a tied shoot-out is rejected as a data
  error).
- **Odds are benchmarks, never features.** `quote_type` is one of
  `opening`, `pre_closing`, `closing`, `unknown`; football-data.co.uk only has opening and
  closing sets from 2019/20, so earlier quotes are `pre_closing`.
- **Temporal snapshots.** `snapshot` stores real observation (retrieval), publication and event
  times; observation times are never back-dated. What a forecast may use is decided by an
  explicit availability policy (`notadegen.availability`): *prospective* forecasts need data
  observed before `forecast_time_utc`; *retrospective* backtests on files downloaded later use
  each event's derived availability time (kickoff + match window + publication delay). See
  docs/availability.md.
- **Reconciled rows.** `fixture` and `result` hold one row per source plus a `reconciled` row
  (`snapshot_id` NULL) built by documented precedence rules; conflicts go to `data_issue`.
- **Missing is explicit.** NULL plus a `missing_reason` where the table has one; never zero.
- **Extensible.** Team statistics are long-format (`team_match_stat.stat`), so corners, cards or
  xG need no schema change. Player tables exist now and stay empty until M6.

Entity types in `provider_mapping`: `competition`, `season`, `team`, `player`, `fixture`.

## Tables

### `competition`

A competition independent of season (EPL, UCL, ...).

Primary key: `competition_id`

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `competition_id` | VARCHAR | no |  |
| `name` | VARCHAR | no |  |
| `country` | VARCHAR | yes | ISO 3166 alpha-3 or NULL for international. |
| `kind` | VARCHAR | no | 'league' | 'cup' | 'international_club'. |
| `gender` | VARCHAR | no | 'men' | 'women'. |

### `season`

One edition of a competition.

Primary key: `season_id`

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `season_id` | VARCHAR | no |  |
| `competition_id` | VARCHAR | no |  |
| `label` | VARCHAR | no | e.g. '2024/25'. |
| `start_date` | DATE | yes |  |
| `end_date` | DATE | yes |  |
| `format` | VARCHAR | yes | e.g. 'double_round_robin', 'league_phase_36'. |

### `team`

A club, stable across renames.

Primary key: `team_id`

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `team_id` | VARCHAR | no |  |
| `canonical_name` | VARCHAR | no |  |
| `country` | VARCHAR | yes |  |

### `player`

A player, stable across transfers.

Primary key: `player_id`

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `player_id` | VARCHAR | no |  |
| `canonical_name` | VARCHAR | no |  |
| `birth_date` | DATE | yes |  |

### `provider_mapping`

Links each internal ID to every provider's own key or label.

Primary key: `entity_type, provider, provider_key`

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `entity_type` | VARCHAR | no | One of ENTITY_TYPES. |
| `internal_id` | VARCHAR | no |  |
| `provider` | VARCHAR | no |  |
| `provider_key` | VARCHAR | no | Provider's ID or exact name string. |
| `valid_from` | DATE | yes | First date the mapping applies (renames). |
| `valid_to` | DATE | yes |  |

### `fixture`

A scheduled or played match.

Primary key: `fixture_id, source`

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `fixture_id` | VARCHAR | no |  |
| `competition_id` | VARCHAR | no |  |
| `season_id` | VARCHAR | no |  |
| `stage` | VARCHAR | yes | e.g. 'regular_season', 'league_phase', 'round_of_16'. |
| `round` | VARCHAR | yes | Provider round label, e.g. 'Matchday 1'. |
| `leg` | INTEGER | yes | 1 or 2 for two-legged ties, else NULL. |
| `home_team_id` | VARCHAR | no |  |
| `away_team_id` | VARCHAR | no |  |
| `neutral_venue` | BOOLEAN | no |  |
| `kickoff_utc` | TIMESTAMPTZ | yes | NULL if only the date is known. |
| `kickoff_date_local` | DATE | no |  |
| `kickoff_time_local` | VARCHAR | yes | Source string, e.g. '20:00'. |
| `kickoff_tz` | VARCHAR | yes | IANA zone assumed for the local time. |
| `kickoff_time_known` | BOOLEAN | no |  |
| `status` | VARCHAR | no | One of FIXTURE_STATUSES. |
| `original_date_local` | DATE | yes | Set when a postponed fixture was moved. |
| `source` | VARCHAR | no | Provider key, e.g. 'football-data.co.uk', 'openfootball'. |
| `snapshot_id` | VARCHAR | yes | Raw snapshot the row was parsed from (NULL if derived). |
| `retrieved_at_utc` | TIMESTAMPTZ | no | When the source data was observed. |
| `schema_version` | VARCHAR | no | SCHEMA_VERSION used when the row was written. |

### `result`

Score by phase. FT is regulation time (90' + stoppage); AET is the cumulative score after extra time; PEN is the shoot-out alone.

Primary key: `fixture_id, phase, source`

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `fixture_id` | VARCHAR | no |  |
| `phase` | VARCHAR | no | One of RESULT_PHASES. |
| `home_goals` | INTEGER | no |  |
| `away_goals` | INTEGER | no |  |
| `source` | VARCHAR | no | Provider key, e.g. 'football-data.co.uk', 'openfootball'. |
| `snapshot_id` | VARCHAR | yes | Raw snapshot the row was parsed from (NULL if derived). |
| `retrieved_at_utc` | TIMESTAMPTZ | no | When the source data was observed. |
| `schema_version` | VARCHAR | no | SCHEMA_VERSION used when the row was written. |

### `team_match_stat`

Long-format team statistics (shots, corners, cards, xG ...). Extensible without schema changes.

Primary key: `fixture_id, team_id, stat, phase, source`

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `fixture_id` | VARCHAR | no |  |
| `team_id` | VARCHAR | no |  |
| `stat` | VARCHAR | no | e.g. 'shots', 'shots_on_target', 'corners', 'yellow'. |
| `phase` | VARCHAR | no | Usually 'FT'. |
| `value` | DOUBLE | yes |  |
| `missing_reason` | VARCHAR | yes |  |
| `source` | VARCHAR | no | Provider key, e.g. 'football-data.co.uk', 'openfootball'. |
| `snapshot_id` | VARCHAR | yes | Raw snapshot the row was parsed from (NULL if derived). |
| `retrieved_at_utc` | TIMESTAMPTZ | no | When the source data was observed. |
| `schema_version` | VARCHAR | no | SCHEMA_VERSION used when the row was written. |

### `player_appearance`

Who played and for how long (M6 research; empty until a licensed source exists).

Primary key: `fixture_id, player_id, source`

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `fixture_id` | VARCHAR | no |  |
| `player_id` | VARCHAR | no |  |
| `team_id` | VARCHAR | no |  |
| `started` | BOOLEAN | yes |  |
| `minute_on` | INTEGER | yes |  |
| `minute_off` | INTEGER | yes |  |
| `source` | VARCHAR | no | Provider key, e.g. 'football-data.co.uk', 'openfootball'. |
| `snapshot_id` | VARCHAR | yes | Raw snapshot the row was parsed from (NULL if derived). |
| `retrieved_at_utc` | TIMESTAMPTZ | no | When the source data was observed. |
| `schema_version` | VARCHAR | no | SCHEMA_VERSION used when the row was written. |

### `player_event`

Goals, assists, cards and other player events (M6 research).

Primary key: `event_id, source`

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `event_id` | VARCHAR | no |  |
| `fixture_id` | VARCHAR | no |  |
| `player_id` | VARCHAR | yes |  |
| `team_id` | VARCHAR | no |  |
| `event_type` | VARCHAR | no | e.g. 'goal', 'own_goal', 'assist', 'yellow'. |
| `minute` | INTEGER | yes |  |
| `added_minute` | INTEGER | yes |  |
| `phase` | VARCHAR | no |  |
| `source` | VARCHAR | no | Provider key, e.g. 'football-data.co.uk', 'openfootball'. |
| `snapshot_id` | VARCHAR | yes | Raw snapshot the row was parsed from (NULL if derived). |
| `retrieved_at_utc` | TIMESTAMPTZ | no | When the source data was observed. |
| `schema_version` | VARCHAR | no | SCHEMA_VERSION used when the row was written. |

### `odds_quote`

A bookmaker price as published by an odds source. Benchmark only, never a feature.

Primary key: `quote_id`

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `quote_id` | VARCHAR | no | Hash of fixture, bookmaker, market, selection, line, quote_type and source. |
| `fixture_id` | VARCHAR | no |  |
| `bookmaker` | VARCHAR | no | e.g. 'pinnacle', 'bet365', 'market_avg'. |
| `market` | VARCHAR | no | e.g. '1x2', 'total_goals', 'asian_handicap'. |
| `selection` | VARCHAR | no | e.g. 'home', 'draw', 'over'. |
| `line` | DOUBLE | yes | e.g. 2.5 for totals; NULL for 1x2. |
| `price_decimal` | DOUBLE | no |  |
| `quote_type` | VARCHAR | no | One of QUOTE_TYPES. |
| `quoted_at_utc` | TIMESTAMPTZ | yes | NULL when the source gives no time. |
| `source` | VARCHAR | no | Provider key, e.g. 'football-data.co.uk', 'openfootball'. |
| `snapshot_id` | VARCHAR | yes | Raw snapshot the row was parsed from (NULL if derived). |
| `retrieved_at_utc` | TIMESTAMPTZ | no | When the source data was observed. |
| `schema_version` | VARCHAR | no | SCHEMA_VERSION used when the row was written. |

### `market_price`

Read-only observation of a prediction-market price (paper-only comparison).

Primary key: `venue, market_ticker, observed_at_utc`

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `venue` | VARCHAR | no | e.g. 'kalshi'. |
| `market_ticker` | VARCHAR | no |  |
| `fixture_id` | VARCHAR | yes |  |
| `selection` | VARCHAR | no |  |
| `yes_bid` | DOUBLE | yes |  |
| `yes_ask` | DOUBLE | yes |  |
| `last_price` | DOUBLE | yes |  |
| `volume` | DOUBLE | yes |  |
| `observed_at_utc` | TIMESTAMPTZ | no |  |
| `source` | VARCHAR | no | Provider key, e.g. 'football-data.co.uk', 'openfootball'. |
| `snapshot_id` | VARCHAR | yes | Raw snapshot the row was parsed from (NULL if derived). |
| `retrieved_at_utc` | TIMESTAMPTZ | no | When the source data was observed. |
| `schema_version` | VARCHAR | no | SCHEMA_VERSION used when the row was written. |

### `snapshot`

One immutable raw file as retrieved. The anchor for all provenance.

Primary key: `snapshot_id`

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `snapshot_id` | VARCHAR | no | sha256 of the raw bytes. |
| `source_url` | VARCHAR | no |  |
| `observed_at_utc` | TIMESTAMPTZ | no | Retrieval time. |
| `published_at_utc` | TIMESTAMPTZ | yes | Source publication time if stated. |
| `event_time_utc` | TIMESTAMPTZ | yes | Time of the thing described, if any. |
| `bytes` | BIGINT | no |  |
| `raw_path` | VARCHAR | no | Path relative to the data directory. |
| `content_type` | VARCHAR | yes |  |
| `is_synthetic` | BOOLEAN | no |  |

### `news_item`

Team news or injury note with timing and uncertainty. Display only until validated.

Primary key: `item_id, source`

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `item_id` | VARCHAR | no |  |
| `url` | VARCHAR | no |  |
| `published_at_utc` | TIMESTAMPTZ | yes |  |
| `event_time_utc` | TIMESTAMPTZ | yes |  |
| `team_id` | VARCHAR | yes |  |
| `player_id` | VARCHAR | yes |  |
| `summary` | VARCHAR | no |  |
| `uncertainty` | VARCHAR | no | 'confirmed' | 'reported' | 'speculative'. |
| `source` | VARCHAR | no | Provider key, e.g. 'football-data.co.uk', 'openfootball'. |
| `snapshot_id` | VARCHAR | yes | Raw snapshot the row was parsed from (NULL if derived). |
| `retrieved_at_utc` | TIMESTAMPTZ | no | When the source data was observed. |
| `schema_version` | VARCHAR | no | SCHEMA_VERSION used when the row was written. |

### `data_issue`

A data-quality finding from validation or cross-source reconciliation. Deterministic: a rebuild from the same snapshots yields the same issues.

Primary key: `issue_id`

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `issue_id` | VARCHAR | no | Hash of check, fixture, season and detail. |
| `check_name` | VARCHAR | no | e.g. 'reconcile_ft', 'league_pairs', 'ht_missing'. |
| `severity` | VARCHAR | no | 'error' (row excluded) | 'warning' | 'info'. |
| `season_id` | VARCHAR | yes |  |
| `fixture_id` | VARCHAR | yes |  |
| `detail` | VARCHAR | no |  |

### `ingest_run`

One pipeline build: which snapshots went in and the hashes of what came out.

Primary key: `run_id`

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `run_id` | VARCHAR | no |  |
| `started_at_utc` | TIMESTAMPTZ | no |  |
| `snapshot_ids` | VARCHAR | no | JSON list of input snapshot IDs. |
| `source_refs` | VARCHAR | no | JSON: source repository -> commit used. |
| `content_hash` | VARCHAR | no | Hash of all canonical tables, excluding retrieval times; identical across machines for the same source files. |
| `table_hashes` | VARCHAR | no | JSON: table -> content hash. |
| `code_version` | VARCHAR | no |  |

### `forecast`

A frozen probability produced before kickoff.

Primary key: `forecast_id`

| Column | Type | Null | Notes |
| --- | --- | --- | --- |
| `forecast_id` | VARCHAR | no |  |
| `fixture_id` | VARCHAR | no |  |
| `model_id` | VARCHAR | no |  |
| `model_version` | VARCHAR | no |  |
| `config_hash` | VARCHAR | no |  |
| `data_hash` | VARCHAR | no | Hash of the input snapshots used. |
| `forecast_time_utc` | TIMESTAMPTZ | no | Information cut-off. |
| `horizon` | VARCHAR | no | e.g. 'T-24h'. |
| `market` | VARCHAR | no |  |
| `selection` | VARCHAR | no |  |
| `line` | DOUBLE | yes |  |
| `probability` | DOUBLE | yes | NULL when abstained. |
| `abstained` | BOOLEAN | no |  |
| `abstain_reason` | VARCHAR | yes |  |
