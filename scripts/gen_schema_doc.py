"""Regenerate docs/schema.md from notadegen.schema. Run after any schema change."""

from pathlib import Path

from notadegen.schema import (
    ENTITY_TYPES,
    FIXTURE_STATUSES,
    PROVENANCE,
    QUOTE_TYPES,
    RESULT_PHASES,
    SCHEMA_VERSION,
    TABLES,
)

INTRO = f"""# Canonical schema (version {SCHEMA_VERSION})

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
- **Provenance on every fact row:** {", ".join(f"`{c.name}`" for c in PROVENANCE)}.
  `snapshot_id` points at the immutable raw file (sha256) it was parsed from.
- **Fixture status** is one of {", ".join(f"`{s}`" for s in FIXTURE_STATUSES)}.
  A postponed match keeps its `fixture_id` (the key excludes the date) and records
  `original_date_local`.
- **Result phases** are kept apart: {", ".join(f"`{p}`" for p in RESULT_PHASES)}. `FT` is
  regulation time and is the forecasting target; `AET` is the cumulative score after extra time;
  `PEN` is the shoot-out alone. Shoot-outs are validated (a tied shoot-out is rejected as a data
  error).
- **Odds are benchmarks, never features.** `quote_type` is one of
  {", ".join(f"`{q}`" for q in QUOTE_TYPES)}; football-data.co.uk only has opening and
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

Entity types in `provider_mapping`: {", ".join(f"`{e}`" for e in ENTITY_TYPES)}.

## Tables
"""


def main() -> None:
    parts = [INTRO]
    for t in TABLES:
        parts.append(f"### `{t.name}`\n\n{t.doc}\n\nPrimary key: `{', '.join(t.primary_key)}`\n")
        parts.append("| Column | Type | Null | Notes |\n| --- | --- | --- | --- |")
        for c in t.all_columns():
            parts.append(f"| `{c.name}` | {c.type} | {'yes' if c.nullable else 'no'} | {c.doc} |")
        parts.append("")
    out = Path(__file__).resolve().parents[1] / "docs" / "schema.md"
    out.write_text("\n".join(parts), encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
