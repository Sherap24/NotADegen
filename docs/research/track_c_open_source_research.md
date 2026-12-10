# Track C: Open-source implementations and published research (NotADegen)

Date: 2026-12-09. Read-only research. **Verified** means I read the primary page: PyPI JSON, the GitHub raw file, the CRAN page, the publisher/RePEc abstract, or the sdist source. **Secondary** means it comes from a summary, a mirror or my own background knowledge and was not checked against the primary source. The GitHub REST API (`gh api`) was blocked in this session, but raw.githubusercontent.com, PyPI and RePEc could be reached. Several journal full texts are paywalled, so for those I only read the abstract.

## 1. Open-source libraries

| Library | Licence | Version / activity | What we could reuse |
|---|---|---|---|
| **penaltyblog** (Python, M. Eastwood) | **MIT**. Verified from the repo `LICENCE` file (the PyPI metadata has no licence field; the README badge says MIT) | **1.13.2**, uploaded 2026-11-23 (verified, PyPI). Actively maintained | `models/__init__.py` in the 1.13.2 sdist (verified) exports `PoissonGoalsModel`, `DixonColesGoalModel`, `BivariatePoissonGoalModel`, `NegativeBinomialGoalModel` (has a `dispersion` parameter), `ZeroInflatedPoissonGoalsModel`, `WeibullCopulaGoalsModel`, `BayesianGoalModel`, `HierarchicalBayesianGoalModel`, `FootballProbabilityGrid`, `dixon_coles_weights(dates, xi=0.0018)` and `goal_expectancy`. `ratings/` contains Elo, Massey, Colley and `PiRatingSystem`. Because it is MIT we can vendor code or use it as a **reference oracle** in tests to cross-check our likelihoods. Its dependencies are heavy (Cython, scrapers, plotting), so cross-checking or porting single formulas is better than adding it as a runtime dependency. |
| **goalmodel** (R, J. C. Lindstrøm / opisthokonta) | **GPL-3** (verified, `DESCRIPTION`) | 0.6.4 dev, installed from GitHub only (verified README) | Poisson, **negbin**, **Conway-Maxwell-Poisson (CMP, handles under- and over-dispersion)** and Gaussian margins. The DC adjustment works with any margin. Also `weights_dc`, `predict_ou`/`predict_btts`, `score_predictions` (RPS/Brier/log) and `expg_from_ou`. GPL: **read it for design only, do not copy code** into a permissively licensed codebase. Useful as an R oracle in a separate environment. |
| **footBayes** (R, Egidi et al.) | GPL-2 (from a CRAN mirror page; possibly stale, so secondary) | 0.2.0, 2023-08-31 per that mirror | Stan models: double/bivariate Poisson, **diagonal-inflated bivariate Poisson**, Skellam, Student-t. Design reference only. |
| **piratings** (R) | GPL-2 (verified, CRAN refman) | 0.1.9 | Pi-ratings with defaults λ=0.035, γ=0.7 and a grid optimiser. penaltyblog's MIT `PiRatingSystem` is the permissive alternative. |
| **mezzala** (Python, B. Torvaney) | Apache-2.0 (verified LICENSE) | 0.0.6, last release **2021-06** (verified PyPI). Dormant | A clean DC implementation with an "adapter" design and time weighting. Small enough to read in full. |
| **soccerdata** | Apache-2.0 (verified PyPI) | 2026.43.0, 2026-10-19. Active | Scrapers (FBref, Understat xG, ClubElo, football-data.co.uk). This is the route to **xG/shots inputs**. Check each source site's terms before scraping. |
| **socceraction** | MIT (verified PyPI) | 1.5.3, 2024-08. Slow | Event-data SPADL/VAEP/xT. Not relevant to pre-match totals. |
| **kloppy** | BSD-3 (verified PyPI) | 3.19.1, 2026-10-03. Active | Loads tracking and event data. Not relevant now. |
| **footballmodels** (dmoggles) | MIT (PyPI) | 1.3.3, 2025-08 | The PyPI description is just "Library for football models". I did not find documented goal models, so I would not rely on it. |

## 2. Published research (focus: totals, O2.5, BTTS)

- **Maher 1982**, *Statistica Neerlandica* 36(3):109-118, doi:10.1111/j.1467-9574.1982.tb00782.x. Abstract **verified**. Finds that independent Poisson with attack/defence parameters fits reasonably well, and that a bivariate Poisson with score correlation of about 0.2 improves the fit. The evidence is goodness of fit, not out-of-sample forecasting.
- **Dixon & Coles 1997**, JRSS C 46(2):265-280, doi:10.1111/1467-9876.00065. Abstract verified; the DOI is secondary. Introduces the low-score τ correction and time-weighted likelihood. **Key point for us (derived algebraically and checked numerically here):** the τ adjustments to the 0-0, 1-0, 0-1 and 1-1 cells sum exactly to zero, and all four cells have total ≤ 2. **DC therefore cannot change P(Over 2.5) at all relative to Poisson.** It does change BTTS and the exact-total distribution. Petretta et al. (arXiv:2103.07272, verified) make the same observation.
- **Karlis & Ntzoufras 2003**, JRSS D 52(3):381-393, doi:10.2307/4128211 (verified citation; abstract not read). Bivariate Poisson with a covariance term λ3 and **diagonal inflation**, which mainly targets draws. Secondary: λ3 adds positive correlation and so widens the totals distribution.
- **Baio & Blangiardo 2010**, J. Appl. Stat. 37(2):253-264, doi:10.1080/02664760802684177. Abstract verified. Hierarchical Bayesian Poisson. The abstract says the hierarchical model can **overshrink**, and the authors add a mixture prior to fix it. This is relevant because it is the principled form of "shrink team effects".
- **Hvattum & Arntzen 2010**, IJF 26(3):460-470. Abstract verified. Elo ratings used as covariates in ordered logit models, evaluated on 1X2 only. Says nothing about totals.
- **Constantinou & Fenton 2013**, JQAS 9(1):37-50, doi:10.1515/jqas-2012-0036. Abstract verified. Pi-ratings "outperform considerably" Elo on EPL. The evidence is 1X2 plus betting returns over 5 seasons, from a single league with a small sample. No totals.
- **Koopman & Lit 2015**, JRSS A 178(1):167-186, doi:10.1111/rssa.12042 (DOI secondary). Abstract verified. Bivariate Poisson with stochastically time-varying (state-space) strengths, reporting positive betting returns on two EPL seasons. This shows dynamic strengths beat static fits plus decay, but on a short test window.
- **Boshnakov, Kharrat & McHale 2017**, IJF 33(2):458-466, doi:10.1016/j.ijforecast.2016.11.006. Abstract verified. Weibull inter-arrival count margins plus a copula. Better fit than Poisson, evaluated on **1X2 and O/U 2.5** with calibration curves and Kelly betting. Secondary: the Weibull count can represent **under-dispersion**. This is one of the few papers that explicitly evaluates O/U 2.5. Their evidence comes from a betting backtest, not a proper-score comparison against a base-rate model.
- **Ley, Van de Wiele & Van Eetvelde 2019**, Statistical Modelling 19(1):55-73. Abstract verified. Compares 10 strength models with RPS, and the bivariate and independent Poisson models came out best. 1X2 only.
- **Wheatcroft 2020**, IJF 36(3):916-932, doi:10.1016/j.ijforecast.2019.11.001. Abstract verified. **GAP ratings built specifically for the O/U 2.5 market**, across 10 leagues. Ratings built from **shots and corners** have "better predictive value than the number of goals". The abstract reports about 0.8% average profit over 12 years. This is the most directly relevant paper. It suggests that **goals alone are too noisy to estimate team-level totals tendencies**, and that shot-based inputs carry the signal.
- **Petretta, Schiavon & Diquigiovanni (arXiv 2103.07272, v2 2022)**. Verified. On 9,130 matches the home/away goal correlation is **-0.085**, and Poisson marginals are rejected via the variance-to-mean ratio, citing Karlis & Ntzoufras 2000 for **overdispersion**. Their Mar-Co model beats DC on O/U 2.5 betting. This is a preprint, and the evidence is betting-scenario based.
- **Egidi & Torelli**: I verified only a 2019 short conference paper comparing goal-based and result-based models, whose conclusion is "not conclusive". The *Social Indicators Research* version was not read (secondary).
- **xG-based models** (secondary): Wheatcroft's GAP and practitioner work suggest shot and xG inputs stabilise attack/defence estimates faster than goals do. I found no peer-reviewed proper-score evidence that they beat the league base rate on BTTS.
- **Beta calibration**, Kull, Silva Filho & Flach, AISTATS 2017 (PMLR v54). Verified PDF. The map is μ(s) = 1/(1+e^{-c}·(1−s)^b / s^a), fitted by logistic regression on [ln s, −ln(1−s)]. It contains the identity map (a=b=1, c=0) and generalises Platt scaling.

**Bottom line on the literature:** almost all published comparisons score 1X2 (RPS) or betting returns. I found **no verified study showing that a goals-only team-strength model beats a league base rate on totals or BTTS under proper scoring rules**. Our null result is therefore plausible and is not evidence of a bug.

## 3. Why team-strength models fail on totals

1. **Low predictable variance.** Total goals T has Var(T) ≈ E[T] ≈ 2.7 per match under Poisson. Only Var(λ+μ) across matches is predictable. If the true expected totals have SD of about 0.3 goals (illustrative; **estimate it from your data**), the predictable share is about 0.09/2.8, roughly 3%. 1X2 depends on the *difference* λ−μ, which varies much more across fixtures.
2. **Estimation noise is larger than the signal.** Each team's attack + defence "totals tendency" is estimated from a few dozen noisy matches. Plug-in point estimates of λ+μ are spread more widely than the truth, which is the classic regression-dilution pattern. A **calibration slope of about 0.5 means the predicted deviations from the league mean are about twice too large.** In other words, signal and noise variance are roughly equal, and the optimal shrinkage factor is about 0.5.
3. **DC does nothing for O2.5** (shown in §2), so moving from Poisson to DC cannot fix totals.
4. **Dispersion.** Marginal goals appear mildly overdispersed (Petretta et al.), and the home/away correlation is slightly negative. Ignoring parameter uncertainty makes predictions too sharp.
5. **League-level drift.** EPL scoring rates move by season. If the model's time-decay pulls the league mean from stale data while team effects absorb the drift, totals become miscalibrated even though 1X2 is barely affected.

## 4. Top 5 recommendations (each a few hours with numpy/scipy)

Fit every tuning parameter on **chronological development folds only** (rolling origin), and score on held-out seasons with log loss, Brier, and calibration slope/intercept, compared against the base rate.

**R1. Shrink the predicted totals component (highest priority).** Write λ = exp(m + s + d/2) and μ = exp(m + s − d/2), where s is the match's log-total deviation from the league mean m and d is the log-ratio. Keep d as fitted, which preserves the 1X2 information. Replace s with k·s, where k∈[0,1] is fitted by maximising dev-fold log-likelihood of the observed (home, away) goals over a 1-D grid or `scipy.optimize.minimize_scalar`. The diagnosis predicts k≈0.5, and k=0 gives a "base-rate totals" model, so this nests the benchmark. Recompute the score matrix to get O2.5 and BTTS. This uses the James-Stein/empirical-Bayes logic of Baio & Blangiardo and costs one parameter.

**R2. Season-level scoring trend term.** Add a league-mean term m_t, either a time-decayed league goals rate with its own half-life (separate from the team-strength decay ξ) or a random walk/EWMA, m_t = (1−α)m_{t−1} + α·log(mean goals in recent matchweek). Fit α on dev data. This removes drift from the team effects.

**R3. Post-hoc calibration of binary markets** (O2.5, BTTS, and optionally each 1X2 class) with **beta calibration**: q = σ(a·ln p − b·ln(1−p) + c). Fit it by 3-parameter logistic regression (`scipy.optimize.minimize` on log loss with a little L2 toward a=b=1, c=0), on an expanding window of past seasons only. Prefer this to isotonic regression, which overfits at around 380 matches per season. Caveat: calibrated O2.5 and BTTS will no longer come from one coherent score matrix. For coherent outputs, prefer R1 or R4.

**R4. Dispersion parameter for the margins.** Replace Poisson with **negative binomial** margins, Var = μ + μ²/θ (one shared θ), or a **CMP** margin with ν (ν<1 overdispersed, ν>1 underdispersed; the normalising constant can be computed by truncating the sum at 15). Fit by MLE. Check the fitted θ/ν. If the data are near Poisson, R1 will matter more. penaltyblog's `NegativeBinomialGoalModel` (MIT) can serve as a cross-check oracle.

**R5. Ensemble with the base rate on the log scale.** p_ens ∝ p_model^w · p_base^{1−w}, normalised over the score grid, or linear pooling for each binary market. Fit w on dev folds, separately per market: expect w around 0.8 or more for 1X2 and much lower for totals and BTTS. This is cheap and guarantees no worse than the base rate in expectation on dev data. It also gives a clean statistic for reporting how much of the model is used per market.

**Also worth doing:**
- Add a bivariate-Poisson λ3 (Karlis & Ntzoufras) or Mar-Co term only after R1 and R2. The evidence that they help totals is weak.
- Feed **shots/xG ratings** (Wheatcroft 2020 GAP) into s from R1. This has the best published evidence for O/U 2.5 specifically, but it needs a new data pipeline (soccerdata; check the sources' terms).
- Use penaltyblog (MIT) as a test oracle for our Poisson, DC, negbin and pi-ratings implementations.

## Sources
- penaltyblog: https://pypi.org/project/penaltyblog/ ; https://github.com/martineastwood/penaltyblog (LICENCE, pyproject.toml via raw.githubusercontent.com)
- goalmodel: https://github.com/opisthokonta/goalmodel (README, DESCRIPTION)
- footBayes: https://search.r-project.org/CRAN/packages/footBayes/index.html ; piratings: https://cran.r-project.org/web/packages/piratings/refman/piratings.html
- mezzala https://pypi.org/project/mezzala/ ; soccerdata https://pypi.org/project/soccerdata/ ; socceraction https://pypi.org/project/socceraction/ ; kloppy https://pypi.org/project/kloppy/ ; footballmodels https://pypi.org/project/footballmodels/
- Maher: https://ideas.repec.org/a/bla/stanee/v36y1982i3p109-118.html
- Dixon & Coles: https://eprints.lancs.ac.uk/id/eprint/19492
- Karlis & Ntzoufras: https://ftp.math.utah.edu/pub/tex/bib/idx/jrss-d-2000/52/3/381-393.html
- Baio & Blangiardo: https://econpapers.repec.org/RePEc:taf:japsta:v:37:y:2010:i:2:p:253-264
- Hvattum & Arntzen: https://ideas.repec.org/a/eee/intfor/v26yi3p460-470.html
- Constantinou & Fenton: https://www.degruyterbrill.com/document/doi/10.1515/jqas-2012-0036/html
- Koopman & Lit: https://econpapers.repec.org/RePEc:bla:jorssa:v:178:y:2015:i:1:p:167-186
- Boshnakov et al.: https://ideas.repec.org/a/eee/intfor/v33y2017i2p458-466.html
- Ley et al.: https://statmod.org/smij/Vol19/Iss1/Ley/Abstract.html
- Wheatcroft 2020: https://econpapers.repec.org/RePEc:eee:intfor:v:36:y:2020:i:3:p:916-932 ; arXiv 2001.09097
- Petretta et al.: https://arxiv.org/pdf/2103.07272
- Egidi & Torelli: https://arts.units.it/handle/11368/2952137
- Kull et al. 2017: https://proceedings.mlr.press/v54/kull17a.html
