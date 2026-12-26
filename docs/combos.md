# Combos: agents that work out the most to pay

Status: second version, 2026-12-26. The owner asked for combos to inform their own decisions, and for no
automated orders. Nothing here places an order or suggests how much to risk.

It uses bookmakers' chances from The Odds API and never Kalshi's prices. The owner compares the answer with
Kalshi in the Kalshi app.

## Who does what

| Part | Kind | Job |
| --- | --- | --- |
| `kalshi-combos` | Skill (orchestrator) | Runs the steps, briefs the agents, writes the answer |
| `news-researcher` | Agent, one per match | Finds sourced team news and saves it to the evidence store |
| `notadegen combos prices` | Code | Reads bookmakers' chances for the result and total goals |
| `notadegen combos price` | Code | Every probability, the fee and the highest price |
| `combo-reviewer` | Agent | Starts fresh, replays the numbers, reads the news, can only reject or lower a price |

Retrieval is a lookup by club and date in the evidence store ([format](research_import.md)). A handful of
notes per match does not need a vector database. News never changes a number: the
[injury backtest](research/injury_impact.md) found no gain from it. It can only stop a combo.

## Use it

1. Add a free Odds API key to `.env` ([steps 1 and 2](prices.md#set-it-up-windows-about-5-minutes)). Each run
   costs 2 of 500 monthly credits. The price recorder shares them.
2. Open the repository in Claude Code and type `/kalshi-combos`. It runs on that Claude plan.
3. Look the combo up in Kalshi's combo builder. If it costs more than the highest price, leave it.

Don't paste Kalshi's price into an AI chat.

## How a combo is priced

1. Our forecast gives a chance for every final score. It is rebuilt from the public ledger's expected goals
   (rounded to two decimals) and win/draw/loss chances, so it can differ slightly from the original.
2. The bookmakers' margin is taken out in proportion. The result uses Pinnacle, Betfair Exchange, Matchbook
   and Smarkets. Total goals adds six more, because few of them list the same line. At least two must agree on
   a line, and prices last seen over 10 minutes earlier are dropped.
3. The grid is moved as little as possible until it agrees with the bookmakers' average. So the market decides
   how likely each side is, and our grid only decides how legs of one match go together.
4. Legs from one match are read off the grid together. Legs from different matches are multiplied, which
   assumes they are unrelated.
5. The cautious chance is the lowest found when one leg at a time moves to the lowest or highest chance any
   bookmaker gives it, minus 2 points for mistakes in the grid. Those 2 points are a judgement based on the
   gaps below, not a measured value.
6. The highest price is the most that, with Kalshi's general taker fee, does not exceed the cautious chance.
   The fee is 7% of price times (1 - price), rounded up on 100 contracts. On a few contracts rounding costs
   more, up to a cent each. Fees change: check the [official schedule](https://kalshi.com/fee-schedule).

Leg names: `home`, `draw`, `away`, `over_2.5`, `under_2.5`, `home_over_1.5`, `away_under_0.5`,
`home_by_over_1.5`, `btts_yes`, `btts_no`. All settle on 90 minutes plus stoppage time.

The list is ordered by how strongly the legs go together, **not by value**. Value needs Kalshi's price.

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

**This does not show an edge over Kalshi or anyone else.** It shows that legs of one match must not be multiplied, which
the people quoting combos surely know too. No Kalshi combo quote has been tested. The grid was scored with
our own leg chances, not with bookmakers'.

In 2023/24 and 2024/25 the grid was less exact: over 2.5 with both teams scoring was forecast at 44.0% and
happened 48.6% of the time. Several pairs are off by a few points, which is as large as any edge to be
expected.

## History

- **2026-12-25:** the first version read Kalshi's public prices, and agents worked with them in one trial. The
  reviewer found two faults, since fixed.
- **2026-12-26:** Kalshi's
  [data terms](https://kalshi-public-docs.s3.amazonaws.com/kalshi-data-terms-of-service.pdf) turned out to bar
  this. They prohibit any use of its data for AI, including "in connection with the use of such technologies,
  tools, or models to generate any information, material, data, derived works, content, or output". Only the
  separate API agreement had been checked, which has no such clause. The files were deleted and the owner chose
  bookmaker prices instead. This is a reading of the terms, not legal advice.
- The Odds API's [terms](https://the-odds-api.com/terms-and-conditions.html) allow storing its data, showing
  values worked out from it and training models on it. They bar reselling it as a data feed.

## What we know about Kalshi's combos

- A combo pays $1 or nothing, and its price comes from [a quote on request](https://help.kalshi.com/en/articles/13823820-combos).
  This tool cannot ask for one without an account, so the owner reads the quote in the combo builder.
- Not every pair can be combined, and the builder shows which. Check there that each leg settles on 90 minutes
  plus stoppage time.
- One [press analysis](https://www.gamblinginsider.com/news/185043/kalshi-parlay-bettors-lose-more-than-headline-numbers-show-money-betting-against-them-is-masking-it)
  of 14 to 27 July 2026 found combo buyers lost 35 cents per dollar, or 17 without World Cup final day.
- A [study of 8.9 million settled combos](https://github.com/jsteng19/kalshi-combos-research) from April and
  May 2026, all sports, found buyers overpaid 3.3 cents on average and 4.1 cents on same-game combos.
- In a [test on all 104 World Cup matches](https://arxiv.org/abs/2607.17765), none of four AI agents
  with web search beat the betting market. That is why agents do not set probabilities here.

## Not covered

- **Never run on real bookmaker prices yet.** The code follows The Odds API's documentation and is tested on
  made-up prices. Its documentation says soccer totals are limited, so some matches may be skipped.
- Goalscorers, corners, first-half markets, cup ties with extra time, competitions other than the Premier
  League, and scoring how past verdicts turned out.
