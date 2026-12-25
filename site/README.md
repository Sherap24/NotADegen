# Front page

A static page for NotADegen. **Status: approved for the portfolio at `/notadegen`, October matches
only (see docs/HANDOFF.md).** It needs no server, API key or
build step: open `index.html`, or serve this folder.

- `index.html`, `style.css`, `app.js`: the page. `card.html`: the portfolio card, 1590 x 766.
- `game.js`: scoring for the percentage game, tested by `tests/test_site_game.py`. Visitors split 100%
  across home, draw and away. Both sides get `100 * (1 - Brier / 2)` points a match, rounded. The end
  screen gives the exact chance that the visitor's percentages would outscore the model's over the
  same matches if the model's were right, so a small lead isn't read as skill. Splits stay in the
  visitor's browser. The Coventry match doesn't count, because the headline gives it away.
- `live.html`, `live.js`: season chances, next matches, which matches matter most and the running record. They read the public
  files on the `ledger` branch each time the page opens, so the page never needs new data copied in.
  It is online at `/notadegen/live` on the portfolio. Remove or update the dated Man City note when that
  case is decided.
  Past forecasts, the reasons under each match and the club picker came from a
  [review of similar products](../docs/research/similar_products_2026-12.md). `record.js` holds their
  wording, tested by `tests/test_site_record.py`. The chosen club stays in the visitor's browser.
  A copy hosted elsewhere must also serve `past.json` and `forecasts.csv`.
- `fpl.html`, `fpl.js`: the FPL picks page ([how it updates](../docs/fpl_picks.md)). `common.js` holds
  what it shares with `live.html`.
- `data.js`: written by `uv run python scripts/export_album.py`.

## Rules

- Photographs of real football, never drawings, mascots, robots or generated images.
- Jokes are about the model, never about the people in the photographs.
- One typeface family, white page, no cards, shadows, badges or section colours.
- No odds, stakes or betting language. Look-back and live forecasts are never pooled.
- Every small sample says it is small.

## Photographs

All four are listed as [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/) in the
[Open Images](https://storage.googleapis.com/openimages/web/index.html) metadata, which is where the
files came from (1024 px versions). Flickr could not be opened from the build machine, so check each
page still shows that licence before publishing. The owner confirmed `alone.jpg` on 2026-12-23. The licence does not cover the rights of people
shown. Cropped by CSS only. The repository's MIT licence does not cover these files.

| File | Title | Author | Source |
| --- | --- | --- | --- |
| `alone.jpg` | Alone | Chris Eason | https://www.flickr.com/photos/mister-e/4946437998 |
| `net.jpg` | IMG_3445 | Spi Cgil Emilia-Romagna | https://www.flickr.com/photos/51572740@N07/15112602877 |
| `ball.jpg` | The Planner Punt | astrangelyisolatedplace | https://www.flickr.com/photos/astrangelyisolatedplace/14991617911 |
| `pitch.jpg` | Bentley sports field | Ryan Bowse | https://www.flickr.com/photos/ryanbowse/4288082345 |

The dashboard (`app/ui.py`) shows `alone.jpg`, `net.jpg` and `pitch.jpg` from this folder.

Typefaces: Sofia Sans and Sofia Sans Extra Condensed, from Google Fonts.

## Data

October results: openfootball (CC0). December scores came through football-data.org and are as
already published in the forecast review. Its redistribution terms are still unverified
(docs/licensing.md), so settle them before publishing, or drop those matches.
