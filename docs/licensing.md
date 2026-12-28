# Licensing

## Code

The code is MIT licensed. See [LICENSE](../LICENSE). The licence covers this project's code only, not
third-party data.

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
| opentimestamps-client | 0.8.0 | LGPL-3.0-or-later | not a dependency: run unmodified, in its own environment, by the [public proof](public_ledger.md#outside-proof-of-time) workflow only. Its library opentimestamps and python-bitcoinlib are also LGPL. Pins are in `.github/ots-requirements.txt` |

Licences of the M0 packages were checked against PyPI metadata on 2026-12-09. The M1 additions
are listed from the projects' well-known licences; PyPI was unreachable from the M1 session, so
re-check them (e.g. `uv run pip-licenses`) before any redistribution. All are permissive.

**Sprint 2 (2026-12-09):** no dependencies were added. Licences were re-checked from installed
package metadata with `uv run --with pip-licenses pip-licenses --from=mixed`; PyPI was reachable
this time. Every runtime and dev package is permissive (MIT, BSD, Apache-2.0, MIT-CMU) except:
- certifi: MPL-2.0, file-level weak copyleft, used unmodified;
- the numpy/scipy wheels bundle libgfortran: GPL-3.0 with the GCC Runtime Library Exception,
  which permits use from non-GPL software.

CI now fails if any installed package declares a GPL or AGPL classifier.

Exact versions are pinned in `uv.lock`. penaltyblog is MIT-licensed (its `LICENCE` file, v1.13.2)
but is not a dependency.

## Third-party data (never committed here)

| Source | Terms | What it means for us |
| --- | --- | --- |
| openfootball england, football.json, champions-league | CC0 1.0 (LICENSE.md read at each pinned commit) | No attribution required; we credit openfootball in the docs and dashboard anyway. Data stays out of git; aggregate metrics are published in docs |
| football-data.org API | Free registered tier, 10 requests/min. Terms read 2026-12-24: credit line required, one application per key, keys not in open-source code. Republishing is not clearly addressed | Raw responses and results are never redistributed. The [public ledger](public_ledger.md) shows fixtures and kickoff times beside our forecasts, with the credit line. The owner accepted this on 2026-12-24 |
| football-data.co.uk (manual CSVs) | Free for private individuals; automated (bot, scraper, AI) collection for commercial or data-training products excluded | Never downloaded by this project. `import-match-stats` reads only files the owner saved by hand; the derived store is under `data/` (git-ignored), research-only, never a model input, never republished |
| StatsBomb open data | User agreement: research use with attribution; no redistribution | Not used in v1.0 |
| The Odds API | Storing its data indefinitely is allowed; republishing it as a data product is not (read 2026-12-25) | Optional private recorder on the owner's PC ([prices.md](prices.md)). It includes Kalshi's prices. Prices stay under `data/` and are never published |
| Kalshi and other betting or exchange data, taken directly | Terms checked 2026-12-24 and 25: [odds_terms.md](research/odds_terms.md). Kalshi's restrict storing and sharing its data, and its website terms bar scripts and AI use | [Combos](combos.md) read its public single-leg prices for the owner's own decisions. Prices stay in `data/` and are never published |
| premierleague.com (injury news page) | Website terms: private and personal use; no database built from its material; no commercial use (read 2026-12-16) | Read by a person to find club statements; never scraped; items cite the club's page |
| Fantasy Premier League API and FPL-derived archives (e.g. vaastav/Fantasy-Premier-League) | FPL terms 28(d) forbid automated extraction; 29 reserves "any Game data" to the Premier League (read 2026-12-16). The archive's MIT licence covers its code only | Not used |
| API-Football (api-sports.io) | Free plan 100 requests/day; no resale; publication needs rights-holder permission (read 2026-12-16) | Not used yet; candidate for an availability backtest on the owner's decision. Data would stay local and unpublished |
| Transfermarkt | Not verified | Not used |

Published outputs (reports, charts) must cite each source and respect these terms. Data licences
and code licences are separate: a permissive code licence grants nothing over third-party data.

## Photographs and typefaces

The photographs in `site/img/` are listed as CC BY 2.0 and are not covered by this repository's MIT
licence. Authors, sources and the check still to do are in [site/README.md](../site/README.md).
Sofia Sans and Sofia Sans Extra Condensed are loaded from Google Fonts, not stored here.
