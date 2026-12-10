# Research evidence import (team news, injuries, suspensions, lineups, tactics)

Command: `uv run notadegen import-research <file.json|file.csv>`. Storage:
`data/research/evidence.jsonl`, which is append-only and git-ignored. The dashboard shows
evidence under **Upcoming fixtures → Team news & research**.

Purpose: bring in source-linked research, for example notes prepared in ChatGPT, without a paid
LLM API. Items are **context for the reader only. No model reads them.** Each stored item carries
`"model_input": false`, and a repository test checks that model code never imports this module.

## Fields

| Field | Required | Notes |
| --- | --- | --- |
| `fixture_date` | yes | `YYYY-MM-DD` (local match day). Items within ±3 days of a fixture are shown with it |
| `team` | yes | Club name; matched like the data (FC/AFC stripped) |
| `category` | yes | `injury`, `suspension`, `lineup`, `tactical`, `manager`, `other` |
| `status` | yes | `confirmed` (official club or league statement, official team sheet), `reported` (credible media), `unverified` (anything else). Never upgraded by the importer |
| `claim` | yes | One factual sentence (max 1000 characters). Summarise and link the source |
| `source_url` | yes | http(s) link to the source |
| `source_name` | yes | Outlet or organisation |
| `retrieved_at_utc` | yes | When the source was read, with a time zone (`2026-12-11T12:00:00Z`) |
| `published_at_utc` | no | Publication time with a time zone. Leave empty if unknown; it is shown as unknown, never guessed |
| `home`, `away`, `player`, `expected_return`, `collected_by`, `notes` | no | Free text |

The import is all-or-nothing. If any item is invalid (no source, bad status, a time without a
time zone, a retrieval time in the future, a publication after retrieval), nothing is imported
and every problem is listed. Re-importing identical items does nothing. A changed claim, such as
"doubtful" becoming "ruled out", is a new item, so the history stays visible.

## Template (JSON)

```json
{"items": [{
  "fixture_date": "2026-12-13", "home": "Example Home FC", "away": "Example Away FC",
  "team": "Example Home FC", "player": "Player Name", "category": "injury", "status": "reported",
  "claim": "Hamstring injury; manager said he is doubtful for Saturday.",
  "expected_return": "unknown", "source_url": "https://example.com/article",
  "source_name": "Example outlet", "published_at_utc": "2026-12-11T09:30:00Z",
  "retrieved_at_utc": "2026-12-11T12:00:00Z", "collected_by": "ChatGPT research (manual)"
}]}
```

(Invented example. Replace every value.)

## Prompt guidance for ChatGPT research

Ask for the JSON above, and ask it to:
- give one item per player and claim;
- link the exact source page, never a search page;
- give the publication time only when the page shows it;
- use `confirmed` only for official club or league sources and the official team sheet;
- say "no information found" rather than guess. Missing news is left missing.
