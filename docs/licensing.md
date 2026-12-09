# Licensing

## Code

No open-source licence has been chosen yet, so the code is "all rights reserved" by default even
though the repository is public. Choosing one (for example MIT or Apache-2.0) is a decision for
the repository owner.

## Dependencies (runtime and dev)

| Package | Version | Licence | Kind |
| --- | --- | --- | --- |
| duckdb | 2.0.1 | MIT | runtime |
| pyarrow | 26.0.1 | Apache-2.0 | runtime |
| numpy | 2.5.5 | BSD-3-Clause | runtime (M1) |
| scipy | 1.18.1 | BSD-3-Clause | runtime (M1) |
| pandas | 3.1.2 | BSD-3-Clause | runtime (M1) |
| streamlit | 1.68.0 | Apache-2.0 | runtime (M1; pulls in altair BSD-3, protobuf BSD-3, tornado Apache-2.0 and others) |
| pytz | 2026.6 | MIT | runtime (M1) |
| pytest | 9.2.0 | MIT | dev |
| ruff | 0.17.6 | MIT | dev |
| pluggy, iniconfig | (lock) | MIT | dev, transitive |
| packaging | (lock) | Apache-2.0 OR BSD-2-Clause | dev, transitive |
| pygments | (lock) | BSD-2-Clause | dev, transitive |
| colorama | (lock) | BSD | dev, transitive (Windows) |

Licences of the M0 packages were checked against PyPI metadata on 2026-12-09. The M1 additions
are listed from the projects' well-known licences; PyPI was unreachable from the M1 session, so
re-check them (e.g. `uv run pip-licenses`) before any redistribution. All are permissive.

Exact versions are pinned in `uv.lock`. penaltyblog is MIT-licensed (its `LICENCE` file, v1.13.2)
but is not a dependency.

## Third-party data (never committed here)

| Source | Terms | What it means for us |
| --- | --- | --- |
| football-data.co.uk | Free for private individuals; not for commercial or data-training products using bots, scrapers or AI | Never downloaded by this project. Only files the owner saves by hand, read locally for reconciliation counts; nothing stored, committed or republished. |
| openfootball (england, football.json) | CC0 1.0 | Primary data from M1. Free to use and redistribute; we still keep data out of git for consistency. Aggregate metrics derived from it are published in docs. |
| StatsBomb open data | User agreement: no redistribution, no commercial use, logo on published analysis | Research only, local only. |
| Kalshi | Not yet reviewed | Review before M4. |
| football-data.org | Account terms, not yet reviewed | Review before M3. |

Published outputs (reports, charts) must cite each source and respect these terms. Data licences
and code licences are separate: a permissive code licence grants nothing over third-party data.
