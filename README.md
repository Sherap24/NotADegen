# NotADegen

[![CI on main](https://github.com/Sherap24/NotADegen/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Sherap24/NotADegen/actions/workflows/ci.yml?query=branch%3Amain)

**Football forecasting, no automated betting.**

NotADegen forecasts Premier League and Champions League matches, tests the models on past
seasons, and keeps a separate ledger of forecasts recorded before kickoff.

It is research. It never places bets. A separate [combo tool](docs/combos.md) estimates the most to pay
for a combination, for the owner's own decisions. It has no proven edge.

**Does it work?** On past seasons, the models predict home/draw/away better than a league-average
baseline. They show no reliable skill on total goals or both teams to score. The live record is
too small to judge.

**Want to look?** [Live forecasts and season chances](https://www.asahilamasherpa.com/notadegen/live), or the
[public record](https://github.com/Sherap24/NotADegen/tree/ledger) behind them.

**Want to check?** [Four commands](#check-it-yourself) run the test suite with no API key.

## Ask an AI assistant about the forecasts

A read-only [MCP server](docs/mcp_server.md) lets Claude and other assistants look up any public forecast,
with its record ID. It needs no key. Claude Sonnet got all [20 test questions](docs/mcp_server.md#test-questions)
right in one run, including 7 it had to refuse.

![Claude looks up Arsenal's 57.8% chance of winning at Fulham and cites the record ID. Asked which Arsenal players are injured, it says the record can't answer that.](docs/img/mcp-session.gif)

This replays [a real session](docs/mcp_server.md#recorded-session). To add the server to Claude Code:

```bash
claude mcp add notadegen -- uv run https://raw.githubusercontent.com/Sherap24/NotADegen/main/mcp_server/server.py
```

## Results

### Historical backtests

Each forecast uses only results available 24 hours before kickoff. The score is log loss on
home/draw/away, where lower is better. The baseline knows league averages but nothing about the
teams, so it is a weak benchmark.

| Matches | Count | Model | Baseline | Model score | Difference [95% interval] |
| --- | --- | --- | --- | --- | --- |
| Premier League validation, 2023/24 to 2024/25 | 760 | Dixon-Coles v1 | 1.069 | 0.956 | −0.113 [−0.140, −0.086] |
| Premier League test, 2025/26 | 380 | Dixon-Coles v1 | 1.084 | 1.028 | −0.056 [−0.091, −0.018] |
| Premier League hold-out, 2026/27 to 12 October 2026 | 60 | Dixon-Coles v1 | 1.106 | 1.041 | −0.065 [−0.160, +0.052] |
| Champions League validation, 2022/23 to 2023/24 | 248 | Elo (CL v1) | 1.050 | 0.913 | −0.138 [−0.183, −0.092] |
| Champions League test, 2024/25 to 2025/26 | 376 | Elo (CL v1) | 1.009 | 0.937 | −0.072 [−0.109, −0.031] |

The 60-match hold-out interval includes zero, so that row alone shows no clear gain.

### Do the percentages mean what they say?

When the model gives a home win 60%, home teams should win about 60% of the time. This groups the 760
validation matches above by Dixon-Coles v1's home-win chance.

| Forecast home win | Matches | Average forecast | Actually won |
| --- | --- | --- | --- |
| Under 20% | 80 | 15% | 11% |
| 20 to 30% | 112 | 26% | 22% |
| 30 to 40% | 134 | 35% | 32% |
| 40 to 50% | 157 | 45% | 47% |
| 50 to 60% | 105 | 54% | 58% |
| 60 to 70% | 101 | 65% | 59% |
| Over 70% | 71 | 78% | 82% |

Most groups land within a few points, and the smaller ones are noisy. The 2025/26 test season was worse: see
[below](#where-the-models-fall-short). `evaluate --split validation` writes the numbers to its report.

### Live record

Since 24 December 2026 an unattended GitHub job has recorded Premier League forecasts before kickoff, up to 72, 24
and 3 hours ahead, on the public [`ledger` branch](https://github.com/Sherap24/NotADegen/tree/ledger). It also
publishes average scores and any missed forecast. Its README has the current numbers. There is no verdict
before 100 matches, under [rules fixed in advance](docs/sequential_verdict.md).

An earlier ledger on the owner's PC started earlier in December and had gaps. The
[forecast review](docs/research/forecast_review_2026-12.md) has its first scores.

### Where the models fall short

- **Total goals, over 2.5 goals and both teams to score:** no Premier League model reliably beats
  the league rate in validation or test. In the Champions League, some Elo variants show small
  gains on goals, and none on both teams to score.
- **Choosing between models:** on the test seasons, Poisson, Dixon-Coles and Elo can't be reliably
  separated.
- **2025/26:** Premier League forecasts were over-confident and expected more goals than were
  scored.
- **Missing inputs:** the models use past results only. Line-ups, injuries, shots and odds are
  not model inputs.

Full methods and tables: [Premier League evaluation](docs/evaluation.md) and
[Champions League evaluation](docs/champions_league.md).

## Check it yourself

You need [Git](https://git-scm.com/downloads) and
[uv](https://docs.astral.sh/uv/getting-started/installation/), which also installs Python. No API
key is needed. These commands are the same on Windows, macOS and Linux:

```bash
git clone https://github.com/Sherap24/NotADegen.git
cd NotADegen
uv sync --locked
uv run pytest -q        # synthetic data only, no network; may take a few minutes
```

To reproduce the Premier League validation row from public CC0 data:

```bash
uv run notadegen ingest
uv run notadegen verify                        # rebuilds the data and compares hashes
uv run notadegen evaluate --split validation   # Dixon-Coles 0.9558, baseline 1.0687
```

[CI](.github/workflows/ci.yml) runs these steps on Ubuntu, and the tests and data checks on
Windows. macOS is not tested.

To check the live record, run `uv run python scripts/public_ledger.py verify`. It tests the hash chain and asks
GitHub when each forecast was published. Match results are not in the record, so you need your own to
recalculate the scores ([details](docs/public_ledger.md)).

## See the dashboard

Public mode needs no key. It downloads the CC0 history and runs the backtests on first start,
which takes a few minutes.

macOS or Linux:

```bash
NOTADEGEN_PUBLIC=1 NOTADEGEN_DATA_DIR=/tmp/notadegen-public uv run streamlit run app/streamlit_app.py
```

Windows PowerShell:

```powershell
$env:NOTADEGEN_PUBLIC = "1"; $env:NOTADEGEN_DATA_DIR = "$env:TEMP\notadegen-public"
uv run streamlit run app/streamlit_app.py
```

It opens at http://localhost:8501. Upcoming Premier League fixtures show no forecast in this mode,
because the free history lags the current season.

A hosted read-only copy is **prepared but not deployed**. See [deployment](docs/deployment.md).

## How it works

```mermaid
flowchart LR
  A["openfootball history<br/>CC0, pinned commits"] --> C["Raw snapshots<br/>and data checks"]
  B["football-data.org<br/>current season, free key"] --> C
  C --> D["Match table<br/>with availability times"]
  D --> E["Frozen models<br/>Poisson, Dixon-Coles, Elo"]
  E --> F["Walk-forward<br/>backtests"]
  E --> G["Pre-kickoff<br/>forecast ledger"]
  F --> H["Streamlit dashboard"]
  G --> H
```

- **No look-ahead:** backtests assert that each training result was available before the forecast.
- **Frozen models:** configurations are hashed, and every test-season run is logged in `config/`.
- **Pre-kickoff ledger:** the code refuses forecasts at or after kickoff. Records are append-only
  and hash-chained, so editing, deleting or reordering a line breaks the chain.
- **Abstention:** stale or incomplete inputs produce a recorded reason instead of a forecast.

The Python package is in `src/notadegen`, the dashboard in `app` and the tests in `tests`.
[Architecture](docs/architecture.md) covers the modules and the test behind each guarantee.

## Full setup

Current-season forecasts need a free football-data.org key. The setup guide has steps for
[Windows](docs/setup.md#windows-setup-powershell-about-10-minutes) and
[macOS and Linux](docs/setup.md#macos-and-linux-setup), plus updates and
[troubleshooting](docs/setup.md#troubleshooting).

Scheduled hourly collection is **Windows-only**, because it uses Task Scheduler. On macOS and Linux
you can run `uv run notadegen collect` by hand.

## Documents

- **Results:** [Premier League](docs/evaluation.md), [Champions League](docs/champions_league.md),
  [December 2026 forecast review](docs/research/forecast_review_2026-12.md),
  [matchweek 16 check](docs/research/matchweek_16_2026-12.md),
  [similar products and what their users ask for](docs/research/similar_products_2026-12.md),
  [model versions](docs/model_versions.md)
- **Design:** [architecture](docs/architecture.md), [forecast ledger](docs/prospective.md),
  [season simulator](docs/season_simulator.md), [match importance](docs/match_importance.md), [public ledger](docs/public_ledger.md) ([live record](https://github.com/Sherap24/NotADegen/tree/ledger)), [security](docs/security.md)
- **Data:** [sources](docs/data_sources.md), [football-data.org](docs/football_data_org.md),
  [match statistics](docs/match_stats.md)
- **Running it:** [setup and troubleshooting](docs/setup.md), [deployment](docs/deployment.md)
- **Project records:** [release checklist](docs/release_checklist.md),
  [maintainer handoff](docs/HANDOFF.md)

## Data and licensing

The code is MIT licensed (see [LICENSE](LICENSE)). Data sources have their own terms: see
[licensing](docs/licensing.md).

No third-party data is committed. Snapshots, the database, the ledger and reports live under the
git-ignored `data/` folder (`NOTADEGEN_DATA_DIR` overrides it). openfootball data is CC0.
football-data.org data is used under your own account's terms. football-data.co.uk files stay on
your machine. Test fixtures under `tests/fixtures/synthetic/` are invented.
