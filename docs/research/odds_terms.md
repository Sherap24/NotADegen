# May we use betting odds as a benchmark?

Date: 2026-12-24. Status: **decided**. The owner chose football-data.co.uk files,
downloaded by hand, with the results kept private. No odds had been downloaded when this was written. This reports what the terms
say. It is not legal advice.

The aim is one comparison: how close are our forecasts to the market's? No bets and no advice.

| Source | Store | Publish raw prices | Publish averages only | What the terms say |
| --- | --- | --- | --- | --- |
| [Kalshi API](https://kalshi-public-docs.s3.amazonaws.com/Kalshi-Developer-Agreement.pdf) | No | No | Unclear, treat as no | Limits the API to a member's own trading. Restricts storing data, and sharing needs written permission |
| [The Odds API](https://the-odds-api.com/terms-and-conditions.html) | Yes | No | **Yes** | Allows keeping data and showing values derived from it, but not downloadable files. Past odds need a paid plan |
| [football-data.co.uk](https://www.football-data.co.uk/data) | Likely yes, if the owner downloads by hand | Unclear, treat as no | Not addressed | Excludes automated and AI collection for commercial or data-training products |
| [TipsAudit](https://github.com/tipsaudit/track-record-public) | Yes on its face | Unclear | Yes on its face, with credit | Labelled CC BY 4.0, but the prices come from unnamed commercial feeds. The [site's terms](https://tipsaudit.com/terms) forbid copying. Covers June 2026 on |
| [Zenodo 17326080](https://zenodo.org/records/17326080) | Yes on its face | Unclear | Yes on its face, with credit | Labelled CC BY 4.0, but holds named bookmakers' prices with no source given |
| Polymarket, Betfair | Unclear | Unclear | Unclear | Polymarket bars crawlers. Betfair's data terms could not be found |

**Added 2026-12-26:** Kalshi's separate [data terms](https://kalshi-public-docs.s3.amazonaws.com/kalshi-data-terms-of-service.pdf)
also bar use with AI tools ([clause](../combos.md#paused-kalshis-terms-bar-ai-use)).

A CC BY label covers only rights the publisher holds. Neither CC BY source shows that it may license other
companies' prices, so **the terms don't settle those two**.

The TipsAudit repository files were read directly. The other pages were read through a summarising tool, so
read the original before relying on a clause.

## What works today without a new source

`scripts/review_past_forecasts.py --match-stats` already compares our models with closing odds from
football-data.co.uk files that the owner downloads by hand. It writes averages to a local folder and
publishes nothing. It uses Pinnacle's prices up to 22 July 2025. The site calls them unreliable after that,
so later matches use the market average.
