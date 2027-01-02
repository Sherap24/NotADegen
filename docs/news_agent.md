# News agent trial

An AI agent reads team news before each Premier League match and may slightly change the Dixon-Coles v1
forecast. Both versions are then scored on the same matches. The question is whether the news helped.

**Status: started on 2 January 2027** with 7 entries, all published before kickoff. The owner approves each
run or turns on a daily one. Matches without an entry count as skipped.

## Who does what

| Step | Done by | Where |
| --- | --- | --- |
| 1. Forecast home, draw and away | Dixon-Coles v1, unchanged | `forecasts.jsonl`, `ledger` branch |
| 2. Read the news and propose a change | The AI agent, once a day ([its instructions](../.claude/skills/news-agent/SKILL.md)) | `news-agent` branch |
| 3. Check the rules, then record | Code in the public job, every half hour or so | `news_agent.jsonl`, `ledger` branch |
| 4. Score after the match | The same job | `scoreboard.json` and the ledger README |

The agent can't write the record itself. The job adds each entry in a commit that GitHub signs and dates, so
`scripts/public_ledger.py verify` can show it was published before kickoff. The record is hash-chained like
the main one, and the main forecasts never change. A fault in the agent's file or code is printed and
skipped: it can't stop the forecasts.

## Rules the code enforces

- No chance moves by more than **5 percentage points**. Changes are in steps of 0.5 and add up to zero, and no
  chance falls below 2%.
- It must name the exact forecast it changes: the T-24h Dixon-Coles v1 record of a match at least 30 minutes
  from kickoff.
- A change needs at least one source: an https link read in the past 24 hours, marked `confirmed` or
  `reported`. If the page shows a date, it must be within 7 days.
- Links to the best-known betting and prediction-market sites are refused.
- The first accepted entry for a match is final.

Code can't tell whether a claim is true or whether the agent saw odds along the way. The links are published
so that anyone can check. A bad entry never blocks a good one.

## Registered in advance

Fixed on **27 December 2026**, before the first entry. The choices live in `src/notadegen/news_agent.py`, and
a test fails if one changes. A new version of the agent's instructions starts a new comparison.

| Choice | Value |
| --- | --- |
| Question | Do the agent's chances fit the results better than unchanged Dixon-Coles v1? |
| Matches | Every match with an accepted entry, including entries that change nothing |
| Measure | How many times likelier the results are under one side than under the other |
| Claim | "Ahead" at 20 times, "behind" at one twentieth, otherwise "too early to say" |
| First shown | 100 finished matches, then updated every 10 |

Order, late results and moved matches work as in the [verdict method](sequential_verdict.md). If the AI model
behind the agent changes, the matches are still pooled, and each entry names its model.

**What the claim means.** The ratio is `exp(n x average log loss gain)`. If Dixon-Coles were exactly right, the
ratio would ever reach 20 at most 5% of the time, however often anyone looks (Ville's inequality). The same
holds the other way round if the agent were exactly right. So "ahead" is evidence against Dixon-Coles'
chances, and in favour of the agent's. It doesn't prove that the *news* was the reason: if Dixon-Coles
leans one way, a habit of nudging the other way would score too. The published entries let anyone check that.

**Why not the interval used for the other models?** It assumes less and needs far more matches. In simulation
it almost never reached a verdict on changes this small, even after 1,000 matches.

**Skipped matches.** The agent could look good by skipping hard matches. The ledger README therefore shows how
many matches it entered out of those possible.

## How long it will take

`uv run python scripts/simulate_news_agent.py` invents results, 4,000 repeats, each match changed by the size
shown. A season has 380 matches, and fewer than 210 remain in 2026/27.

| Size of change | Who is exactly right | "Ahead" by 200 matches | By 380 | By 1,000 |
| --- | --- | --- | --- | --- |
| 2 points | The agent | 0.1% | 1.8% | 28.9% |
| 3 points | The agent | 3.4% | 20.1% | 70.3% |
| 5 points | The agent | 37.0% | 72.1% | 97.5% |
| 5 points | Dixon-Coles (a false claim) | 1.3% | 2.8% | 3.8% |

These are best cases: real changes will be smaller and only partly right. **Expect "too early to say" this
season.**

There is no backtest, because the AI may already know how past matches ended.

## The proposal file

```json
{
  "version": "news_agent_v1",
  "ai_model": "the model that made this",
  "made_at_utc": "2030-11-30T09:05:00+00:00",
  "matches": [{
    "base_hash": "copied from the due list",
    "home": "Example Home FC", "away": "Example Away FC",
    "points": [-2, 0.5, 1.5],
    "why": "Home miss three regular defenders. Away have no new absences.",
    "evidence": [{
      "team": "Example Home FC", "claim": "Three defenders ruled out by the manager.",
      "status": "confirmed", "url": "https://example.com/team-news",
      "published_date": "2030-11-29", "read_at_utc": "2030-11-30T09:01:00+00:00"
    }]
  }]
}
```

(Invented example.) `points` are percentage points for home, draw and away. `published_date` is `null` when the
page shows no date. Texts are at most 300 characters.

## Turning it on and off

One run a day at about 09:00 UTC covers every match that day. It needs a scheduled Claude task that can push to
the `news-agent` branch, and it uses the owner's Claude plan. To stop, turn the task off. The entries stay, and
finished matches are still scored.
