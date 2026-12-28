# Private price recorder

It saves Kalshi's and the bookmakers' soccer prices at the same moments, on your PC only. It then checks on
paper whether Kalshi's prices would have beaten the closing price. It places no orders.

## Set it up (Windows, about 5 minutes)

1. Get a free key at [the-odds-api.com](https://the-odds-api.com/). The free plan has 500 credits a month.
2. Add this line to `.env` in your NotADegen folder, with your own key:

   ```
   THE_ODDS_API_KEY=your-key
   ```

3. Check it once. This uses one credit:

   ```powershell
   uv run notadegen prices-check
   ```

   Compare the Kalshi prices it shows with the "Yes" prices in your Kalshi app. **If no Kalshi prices appear,
   or they differ by more than a cent or so, stop here:** the paper results would be wrong.
4. Start recording:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\register_collect_task.ps1 -Prices
   Start-ScheduledTask -TaskName NotADegenPrices
   ```

See the results so far at any time with `uv run notadegen prices-report`. To stop, run
`Unregister-ScheduledTask -TaskName NotADegenPrices`.

The PC must be on, awake and logged in. A missed time stays missing.

## What it saves

| Name | Time before kickoff |
| --- | --- |
| `day` | 24 to 22 hours |
| `three_hours` | 3 to 2 hours |
| `lineups` | 60 to 35 minutes, after Premier League line-ups are out |
| `close` | the last 5 minutes |

Each request covers every upcoming match and costs one credit. With about five kickoff times a round, the
Premier League should need about 80 to 100 credits a month. Recording stops when 20 are left. To add
leagues, run `setx NOTADEGEN_PRICE_LEAGUES "soccer_epl,soccer_spain_la_liga"`, then log out and back in.
Each one adds a similar cost.

Prices go to `data/prices/snapshots.jsonl`, which git ignores. Don't commit, publish or share that file, and
don't paste it into an AI chat. The Odds API allows storing its data but not republishing it. Kalshi's own
[data terms](https://kalshi-public-docs.s3.amazonaws.com/kalshi-data-terms-of-service.pdf) bar AI use.
`prices-report` shows counts and averages only.

## The rules, fixed on 25 December 2026

These are `paper_v1`. They were set before any price was recorded.

- **Fair price:** the margin-free average of Pinnacle, Betfair Exchange, Matchbook and Smarkets. At least two
  must have prices less than 30 minutes old. Kalshi is left out.
- **Taking a price (`taker`):** a paper purchase at Kalshi's listed price when fair value beats the price plus
  fee by at least 1 cent. The first time that shows such a gap counts.
- **Offering a price (`maker`):** a paper bid 1 cent below fair value on each outcome, left a day ahead. It
  counts as filled only if a later saved price is at or below the bid.
- **Score:** fair closing price divided by the cost including the fee, minus 1. Each match counts once per kind.
- **Verdict:** made once, on the first 150 scored matches of each kind. The answer is "continue" only if the
  95% range, from resampling whole weeks, is entirely above zero. Otherwise it is "drop".

## Limits

- **Never run on real answers yet.** The code follows The Odds API's documentation and is tested on made-up
  prices.
- **Fees:** the documentation doesn't say whether Kalshi prices include the fee. The rules add it.
- **Size is unknown.** A listed price may be good for only a few contracts.
- **Offered prices are judged roughly.** A fill between two saved times is missed, and a real bid has to queue.
- **It may take a long time.** Large gaps look rare, so 150 `taker` matches could take more than a season.
- **It is not proof of profit.** Beating the close on paper doesn't show that real orders would fill.
