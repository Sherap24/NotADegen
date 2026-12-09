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
| pytest | 9.2.0 | MIT | dev |
| ruff | 0.17.6 | MIT | dev |
| pluggy, iniconfig | (lock) | MIT | dev, transitive |
| packaging | (lock) | Apache-2.0 OR BSD-2-Clause | dev, transitive |
| pygments | (lock) | BSD-2-Clause | dev, transitive |
| colorama | (lock) | BSD | dev, transitive (Windows) |

Licences checked against PyPI metadata on 2026-12-09. All are permissive and compatible with any
licence the owner chooses.

Exact versions are pinned in `uv.lock`. penaltyblog is **not** a dependency: its licence could not
be confirmed (see data_sources.md).

## Third-party data (never committed here)

| Source | Terms | What it means for us |
| --- | --- | --- |
| football-data.co.uk | Free for private individuals; not for commercial or data-training products using bots, scrapers or AI | Private research only, local copies only, no republication of files. Owner sign-off needed before scripted downloads. |
| openfootball | CC0 1.0 | Free to use and redistribute; we still keep data out of git for consistency. |
| StatsBomb open data | User agreement: no redistribution, no commercial use, logo on published analysis | Research only, local only. |
| Kalshi | Not yet reviewed | Review before M4. |
| football-data.org | Account terms, not yet reviewed | Review before M3. |

Published outputs (reports, charts) must cite each source and respect these terms. Data licences
and code licences are separate: a permissive code licence grants nothing over third-party data.
