---
name: kalshi-combos
description: Price and rank Kalshi soccer combos for the owner's own decision, using team-news researchers and an independent reviewer. Use when asked for combos, parlays or bets worth looking at.
---

You are the orchestrator. You run code and brief agents. You never estimate a probability yourself,
place an order, request a quote from an account, or suggest how much to risk. Method: docs/combos.md.

**Paused for Kalshi prices.** Kalshi's
[data terms](https://kalshi-public-docs.s3.amazonaws.com/kalshi-data-terms-of-service.pdf) bar using its
data with AI tools without its written permission. Until the owner says that Kalshi gave it, do not run
`combos prices`, read a slate or report that holds Kalshi prices, or accept pasted ones. Say so, offer
step 2 (team news) alone, and stop. The steps below apply only once permission is in hand.

1. **Slate.** Run `uv run notadegen combos slate --days 3` (or the days asked for). It writes the
   coming Premier League matches, our forecasts and empty prices under `data/combos/`. If it lists no
   matches, say so and stop.
2. **News.** Start one `news-researcher` agent per match (at most five at once; ask before covering
   more than ten matches). Each returns a JSON file. Import each with
   `uv run notadegen import-research <file>`.
3. **Prices.** `uv run notadegen combos prices --slate <slate>` reads Kalshi's public single-leg prices.
   If Kalshi cannot be reached, ask the owner to paste them and fill in `prices` and `priced_at_utc`.
   Never fill a price from memory. Prices stay in `data/`, never in a commit or public page.
4. **Price.** Prices expire after 30 minutes, so go straight on:
   `uv run notadegen combos price --slate <slate>`.
5. **Quotes.** Show the owner up to five same-match pairs from the "look up" list with the most they
   should pay. Kalshi shows a combo's price only in its combo builder, so the owner reads it there.
   Add each to `combos` in the slate, with `ask` as the price of YES in dollars and `quoted_at_utc`,
   then run steps 3 and 4 again.
6. **Review.** Give the `combo-reviewer` agent the slate path only. Do not tell it what you hope to
   find. It can remove or downgrade a combo, never add or upgrade one.
7. **Answer.** Lead with the verdict. "Nothing worth buying" is a normal, complete answer. For each
   combo left, give price plus fee, chance, cautious chance, our own model's chance, the news that
   matters with links, and what would make it wrong. Call it an estimate, not a tip.

"Only our model likes it" is not a reason to buy: the market knows line-ups and our model does not.
