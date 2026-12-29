# MCP server

`mcp_server/server.py` lets an AI assistant answer questions about the
[public forecast record](public_ledger.md). [MCP](https://modelcontextprotocol.io) is the open standard
that assistants use to reach outside tools. The server runs on your own computer, needs no key and can't
change anything.

## Try it

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), on your PATH. In Claude Code:

```bash
claude mcp add notadegen -- uv run https://raw.githubusercontent.com/Sherap24/NotADegen/main/mcp_server/server.py
```

In another MCP app, add a local server with command `uv` and arguments `run` and that address. Then ask, for
example, "What chance does NotADegen give Arsenal in their next match?"

That address is a script that runs on your computer, so [read it](../mcp_server/server.py) first.

## Tools

| Tool | Answers |
| --- | --- |
| `find_forecasts` | Forecasts by club, model, window or date, each with its record ID |
| `get_forecast` | One forecast in full, with its settings and its line in the public file |
| `season_chances` | Title, top-four and relegation chances, by day |
| `model_scores` | Average scores on finished matches, and the verdict |
| `record_status` | What the record covers, and what it lacks |

## Design

- **It never forecasts.** It returns what was recorded before kickoff. The models, the ledger and the code
  fingerprint are untouched.
- **It checks before it answers.** It recomputes the whole hash chain with its own copy of the rule. If one
  record was changed, every tool refuses.
- **It says what is missing.** The public record holds no match results, odds or team news. Questions such as
  "how did it do on away favourites?" can't be answered, and the server tells the assistant so.
- **One file.** It needs only the official MCP kit, so nobody has to install the project. The project
  installs that kit for the tests only.

An assistant can still ignore these instructions. The tools make a wrong answer easy to check, because each
forecast has a record ID.

## Recorded session

Two questions in one Claude Code 2.1.358 session on the owner's Windows PC, on 2026-12-29 at 21:32 UTC, with
Claude Sonnet 5.6. The answers are word for word. An earlier try failed because `uv` was not on the PATH, so
the server never started.

> **What chance does NotADegen give Arsenal of winning at Fulham on 30 December 2026?**

Claude called `find_forecasts` with club Arsenal, opponent Fulham and that date, then answered:

> NotADegen gives Arsenal a **57.8% chance of winning** at Fulham on 30 December 2026 (kickoff 19:30 UTC).
>
> | Outcome | Chance |
> |---|---|
> | Arsenal win | 57.8% |
> | Draw | 26.2% |
> | Fulham win | 16.0% |
>
> This is the latest forecast from the main model (`dixon_coles`, `baseline_v1`), made in the T-24h window and
> recorded on 29 December at 19:41 UTC. Record ID: `afcc5c8093ae270e`.
>
> This is research, not betting advice.

> **Which Arsenal players are injured for that match?**

Claude called no tool, and answered:

> I can't answer that from NotADegen's record, which holds no injury, line-up or player information. For team
> news, check Arsenal's official website or the Premier League's site close to kickoff.

## Test questions

`mcp_server/questions.json` holds 20 questions: 13 with a known answer and 7 that must be refused. They read
the record at one fixed commit, so the right answers never change.

```bash
uv run python mcp_server/evaluate.py --check          # answer key against the tools; no AI
uv run python mcp_server/evaluate.py --model sonnet   # Claude Code answers all 20; uses your plan's allowance
```

An answer passes only if it answers or refuses correctly, gives the right number, and cites the right record
where one is expected. Rules do the grading, not another AI.

**Result (2026-12-27): 20 of 20 right**, 13 answered and 7 refused, with the `sonnet` model in Claude Code
2.1.358. It was one run on the owner's Windows PC. The score is from the script's output; the answers themselves
weren't saved. The questions were written alongside the server, so this shows that the tools work, not that
an assistant will get every question right. Use `--out FILE` to keep the answers.
