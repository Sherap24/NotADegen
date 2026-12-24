# A verdict you can check every week

The public record is rescored every hour. An ordinary 95% interval is right 95% of the time only if you
look once. Look every week and stop when it seems clear, and it will mislead you far more often. The
"Verdict so far" table uses intervals that stay valid however often anyone looks.

## Registered in advance

Fixed on **24 December 2026**, when the live record had **no scored matches**. The date on GitHub of the
commit that added this page is the public evidence. The choices live in
`src/notadegen/evaluation/sequential.py`, and a test fails if one changes.

| Choice | Value |
| --- | --- |
| Question 1 | Dixon-Coles v1 against the league average (naive v1) |
| Question 2 | v4 average (trial) against Dixon-Coles v1 |
| Score | Log loss on home/draw/away, the score the v4 rule uses. Lower is better |
| Window | T-24h only (24 to 3 hours before kickoff) |
| Error rate | 5% for both questions together, 2.5% each |
| Tuning (`v_opt`) | 110 and 2.4: about one season of development matches, 2009/10 to 2022/23 |
| First shown | 100 matches, then updated every 10 |

Everything else on the scoreboard is descriptive: other models, scores and windows, and the ordinary
intervals. The three windows are views of the same match, so they are never pooled.

Verdicts: **ahead** if the whole interval is below zero, **behind** if it is wholly above, otherwise
**too early to say**. "Too early to say" doesn't mean the models are equal. A verdict describes the average
over the matches so far, so it can change as matches are added.

## What is guaranteed

For match *i*, let `d_i` be the model's log loss minus the reference's. Let `G_{i-1}` hold both forecasts
for match *i* and the results of all matches before it in the fixed order. The target after *t* matches is

`D_t = average over i <= t of E[d_i | G_{i-1}]`

This is how much better or worse the forecasts were in expectation, on the matches actually played. It may
drift over time. "Ahead" rejects the null hypothesis that `D_t` is zero or above (the model was no better on
average), and "behind" rejects that it is zero or below. The guarantee is stronger than one test: with probability at least 97.5%, the interval contains `D_t` at **every**
*t* at once. So it holds at any moment you choose to look or stop.

### Why log loss needs no clipping

Log loss differences have no fixed limit. But once both forecasts are written down, `d_i` can take only three
values, `log(q/p)` for a home win, draw or away win. Their range `w_i` is known before kickoff. Hoeffding's
lemma then gives, for every real `s`:

`E[exp(s (d_i - E[d_i | G_{i-1}])) | G_{i-1}] <= exp(s^2 w_i^2 / 8)`

With `S_t` the sum of the centred differences and `V_t` the sum of `w_i^2 / 4`, `exp(s S_t - s^2 V_t / 2)` is a
nonnegative supermartingale starting at 1. Averaging it over `s` from a normal distribution with variance
`1/rho` keeps that property. By Ville's inequality the average exceeds `1/alpha` at any time with
probability at most `alpha`. Solving for `S_t`:

`|mean difference - D_t| <= sqrt((V_t + rho) log((V_t + rho) / (alpha^2 rho))) / t` for all *t*

This is the Hoeffding-style confidence sequence (Theorem 1) with the normal mixture boundary (Eq. 17) of
Choe and Ramdas, [Comparing Sequential Forecasters](https://arxiv.org/abs/2110.00115). Their Theorem 1 uses
one constant scale. Ours uses the known range of each match, which the argument above allows. `rho` is
set so the interval is tightest at `V_t = v_opt`. That choice affects width, never validity.

A forecast that gave an outcome probability zero would have no finite range. Such a pair is left out before
kickoff, never clipped.

## Which matches count, and in what order

- **Entry** is decided before kickoff: both models must have forecast the match in the T-24h window, in the
  same run. Missed windows and abstentions never enter and are counted under Coverage.
- **Order** is the forecast kickoff time, then the fixture ID.
- **Late results hold everything up.** Matches after an unfinished one wait, so a late result can't slip in
  behind matches already counted.
- **Postponed or moved matches** are dropped, as on the scoreboard. The new date counts only with new
  forecasts. The target covers matches played as scheduled. A match abandoned and later moved is dropped too.
- **Code versions are pooled.** The question is about the forecasts as published, whatever code made them.
  Restarting after each code change would give extra chances of a false claim.

**Matches at the same time.** The guarantee needs no independence between matches. Each `d_i` is compared with
its own expectation given the matches earlier in the order, even those still being played when the forecast
was made. A forecast can't contain the result of a later match in the order, because it's made before its
own kickoff. An extra assumption is needed only to read `D_t` as the advantage *at the moment of
forecasting*: overlapping matches must not inform each other's results beyond what was known then.

## Limits

- If the provider corrects a result or edits a kickoff time after a match has counted, the past sequence
  changes. The same can happen when next season's build replaces provider data with openfootball history, if
  a kickoff time differs. The guarantee doesn't cover such edits. Check this at the season change.
- A match that vanishes from the feed, or never gets a result, holds the sequence until the source is fixed.
- It covers chance, not mistakes in data or code.

## Simulation check

`scripts/simulate_sequential.py`, with real development forecasts from 2009/10 to 2022/23 (5,320 matches).
Results were invented so that neither model was better on any match. 4,000 repetitions, a look every ten
matches. The table shows how often each interval ever claimed a difference.

| Interval | Q1, 380 matches | Q1, 1,000 | Q2, 380 | Q2, 1,000 |
| --- | --- | --- | --- | --- |
| Published (allowed 2.5%) | 0.00% | 0.13% | 0.05% | 0.10% |
| Same method at 95%, every match from the first | 0.03% | 0.35% | 0.13% | 0.27% |
| Ordinary 95%, looks from match 80 | **21.7%** | **29.1%** | **21.1%** | **29.6%** |
| Ordinary 95%, one look at the end | 4.8% | 5.2% | 5.4% | 5.0% |

The ordinary interval here treats matches as independent; the scoreboard's resamples weeks. The published
interval is much stricter than it has to be. That is the price of assuming nothing about the results.

How long a true gain takes to show, resampling whole weeks with their real results (500 repetitions):

| Question | Development gain | By 210 matches | By 380 | By 1,000 | By 5,000 |
| --- | --- | --- | --- | --- | --- |
| 1. Dixon-Coles against league average | -0.090 | 11% | 52% | 100% | 100% |
| 2. v4 against Dixon-Coles | -0.002 | 0% | 0.4% | 0.8% | 10% |

So question 1 typically needs about a full season (median 375 matches). **Question 2 will probably never be
settled this way.** Expect "too early to say" for years. These models were tuned on the same seasons, so
even these figures are somewhat favourable.

By calculation, not simulation, a Brier score version would need roughly a quarter fewer matches for question 1 and about the same for
question 2. We kept log loss so there is one headline score, matching the v4 rule.

## What is published

Only the average, rounded to three decimals, and the interval. The interval's width comes from the forecasts
alone, so it carries no result. Updates every ten matches mix ten results at a time. No per-match values or
running path are published. The scoreboard's averages were already public and are unchanged; those
do move with each match, and this table doesn't add to that.

## Relation to the v4 promotion rule

The [frozen v4 rule](research/score_driven_average.md#decision-rule-fixed-now) is unchanged: at least 150
matches, then promote only if the ordinary interval is entirely below zero, otherwise retire. That rule is one
planned decision. This page is additional evidence. It can't promote or retire v4. If the two disagree, report
both. "Too early to say" here is the expected answer even if v4 is truly better.

## Reproduce

```bash
uv run python scripts/simulate_sequential.py --data-dir data --cache /tmp/dev_forecasts.pkl
```

Rebuilding the forecasts took 23 minutes on a busy machine. The simulation then takes seconds.
