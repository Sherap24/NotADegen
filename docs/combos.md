# Combos: agents that price combinations of soccer contracts

Status: first version, 2026-12-25. The owner asked for ranked combos to inform their own decisions, and
for no automated orders. Nothing here places an order or suggests how much to risk.

## Paused: Kalshi's terms bar AI use

Found on 2026-12-26, after the first trial. Kalshi's
[data terms](https://kalshi-public-docs.s3.amazonaws.com/kalshi-data-terms-of-service.pdf) say that use of any
Kalshi data "in connection with the use of such technologies, tools, or models to generate any information,
material, data, derived works, content, or output is expressly prohibited", where the technologies are machine
learning and artificial intelligence. The terms also list software development, scraping and copying among
the uses that need written consent.

- **Agents must not read Kalshi prices**, whether fetched, pasted or in a report, without Kalshi's written
  permission.
- The terms describe website content. The separate API agreement has no AI clause and allows a member's own
  trading. Whether the data terms also cover the API is unclear, so this project assumes they do.
- `notadegen combos` involves no AI when the owner runs it in their own terminal. Whether the terms allow that is
  the owner's call. Keep its output out of AI chats.
- The 2026-12-25 trial did have agents read Kalshi prices. Those files were deleted. This was a mistake: only
  the API agreement had been checked.

This is a reading of the terms, not legal advice.

## Who does what

| Part | Kind | Job |
| --- | --- | --- |
| `kalshi-combos` | Skill (orchestrator) | Runs the steps, briefs the agents, writes the answer |
| `notadegen combos prices` | Code | Reads Kalshi's public single-leg prices: result, total goals, both teams to score |
| `news-researcher` | Agent, one per match | Finds sourced team news and saves it to the evidence store |
| `notadegen combos price` | Code | Every probability, fee, verdict and the ranking |
| `combo-reviewer` | Agent | Starts fresh, replays the numbers, reads the news, can only reject or downgrade |

Retrieval is a lookup by club and date in the evidence store ([format](research_import.md)). A handful of
notes per match does not need a vector database. News never changes a number: the
[injury backtest](research/injury_impact.md) found no gain from it. It can only stop a combo.

The command is `/kalshi-combos` in Claude Code. It currently stops before any Kalshi price.

## How a combo is priced

1. Our forecast gives a chance for every final score. It is rebuilt from the public ledger's expected goals
   (rounded to two decimals) and win/draw/loss chances, so it can differ slightly from the original.
2. That grid is moved as little as possible until it agrees with Kalshi's prices for the single legs. So
   the market decides how likely each leg is, and our grid only decides how legs of one match go together.
3. Legs from one match are read off the grid together. Legs from different matches are multiplied, which
   assumes they are unrelated.
4. The cautious chance takes every leg at its bid instead of the middle price. It allows for the gap between
   bid and ask, not for mistakes in our grid.
5. Cost is the price plus Kalshi's general taker fee, 7% of price times (1 - price), rounded up on 100
   contracts. On a few contracts rounding costs more, up to a cent each. Fees change: check the [official schedule](https://kalshi.com/fee-schedule).

| Verdict | Meaning |
| --- | --- |
| worth a look | Even the cautious chance beats the cost |
| too close to call | The chance beats the cost, the cautious one does not |
| only our model likes it | Beats the cost only if our model is right and the market is wrong |
| overpriced | None of them beats the cost |

Combos are ranked by cautious chance minus cost. Prices older than 30 minutes, matches that have started,
contradictory prices and unsupported legs are refused with a reason.

## Does the same-match part work?

`scripts/backtest_combos.py`, rules fixed before the first run, nothing tuned. It compares the chance of
two legs both happening, read off the grid, with multiplying the two single chances. Lower log loss is
better.

| Seasons | Matches | Grid minus multiplying [95% interval] |
| --- | --- | --- |
| 2001/02 to 2022/23 | 8,360 | -0.0174 [-0.0182, -0.0166] |
| 2023/24 and 2024/25 | 760 | -0.0162 [-0.0186, -0.0138] |

| Pair (2001/02 to 2022/23) | Grid | Multiplied | Happened |
| --- | --- | --- | --- |
| Over 2.5 and both teams score | 37.8% | 24.8% | 39.3% |
| Home win and over 2.5 | 26.9% | 22.7% | 27.2% |
| Draw and over 2.5 | 5.3% | 12.0% | 6.1% |
| Home win and both teams score | 19.1% | 22.1% | 19.7% |

**This does not show an edge over Kalshi.** It shows that legs of one match must not be multiplied, which
the people quoting combos surely know too. No Kalshi combo quote has been tested. The grid was scored with
our own leg chances, not with market prices.

In 2023/24 and 2024/25 the grid was less exact: over 2.5 with both teams scoring was forecast at 44.0% and
happened 48.6% of the time. Several pairs are off by a few points, which is as large as any edge to be
expected.

## First trial, 2026-12-25

Real single-leg prices were read for 10 matches. The news and review agents ran on one, Aston Villa v Leeds.
The reviewer found that some price limits were a cent too high and that one event was listed three times.
Both are fixed. No combo quote was available, so no verdict on a real combo has been given.

## What we know about Kalshi's combos

- A combo pays $1 or nothing, and its price comes from [a quote on request](https://help.kalshi.com/en/articles/13823820-combos).
  This tool cannot ask for one without an account, so the owner reads the quote in the combo builder.
- Read from the public API on 2026-12-25: Premier League result, total, both teams to score, spread, team
  total, first-half and corner contracts can go into one combo, at least two legs, one from each group.
  Goalscorers were not on that list. The three groups used here settle on 90 minutes plus stoppage time.
- One [press analysis](https://www.gamblinginsider.com/news/185043/kalshi-parlay-bettors-lose-more-than-headline-numbers-show-money-betting-against-them-is-masking-it)
  of 14 to 27 July 2026 found combo buyers lost 35 cents per dollar, or 17 without World Cup final day.
- A [study of 8.9 million settled combos](https://github.com/jsteng19/kalshi-combos-research) from April and
  May 2026, all sports, found buyers overpaid 3.3 cents on average and 4.1 cents on same-game combos.
- In a [test on all 104 World Cup matches](https://arxiv.org/abs/2607.17765), none of four AI agents
  with web search beat the betting market. That is why agents do not set probabilities here.
- Kalshi's [developer agreement](https://kalshi-public-docs.s3.amazonaws.com/Kalshi-Developer-Agreement.pdf)
  limits its API to a member's own trading and forbids sharing the data. Prices stay in `data/`, which git
  ignores.

## Not covered

Goalscorers, corners, first-half markets, cup ties with extra time, competitions other than the Premier
League, and scoring how past verdicts turned out.
