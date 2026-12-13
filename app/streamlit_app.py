"""Local dashboard for NotADegen: data coverage, fixture forecasts, team history, evaluation.

Run with ``uv run streamlit run app/streamlit_app.py``. Paper-only statistical research.
Thin UI layer: all data and model logic lives in ``dashboard_data``.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cl_section  # noqa: E402
import dashboard_data as dd  # noqa: E402
import intel_data as intel  # noqa: E402

SECTIONS = ["Upcoming fixtures", "Data coverage & freshness", "Fixture forecast",
            "Team history", "Model evaluation", "Prospective ledger", "Limitations & warnings"]
CL_SECTIONS = ["Upcoming fixtures", "Data coverage & freshness", "Model evaluation",
               "Prospective ledger", "Limitations & warnings"]
COMPETITIONS = {"Premier League": "PL", "Champions League": "CL"}
MODE_RETRO = "Historical example (retrospective)"
MODE_SCHED = "Scheduled fixtures (2026/27)"
FOOTER = "Paper-only statistical research. Not betting advice."


@st.cache_data(show_spinner="Loading database...")
def load_frame(key: tuple) -> pd.DataFrame:
    return dd.build_frame(dd.load_tables(Path(key[0])))


@st.cache_resource(show_spinner="Fitting models...", max_entries=16)
def fit_cached(key: tuple, anchor_iso: str, cfg_json: str, _train: pd.DataFrame):
    return dd.fit_models(_train, pd.Timestamp(anchor_iso), json.loads(cfg_json))


def show_df(df: pd.DataFrame) -> None:
    st.dataframe(df, hide_index=True)


# --- sections -----------------------------------------------------------------------------------
def section_coverage(df: pd.DataFrame, base: Path) -> None:
    st.header("Data coverage & freshness")
    report = dd.load_ingest_report(base)
    now = pd.Timestamp.now(tz="UTC")
    fresh = dd.freshness(df, now)
    if fresh["stale"]:
        st.warning("Source lag: " + dd.freshness_message(fresh) + " The newest season "
                   f"({fresh['newest_season']}) may be incomplete; forecasts for it rest on "
                   "old inputs.")
    else:
        st.info(dd.freshness_message(fresh))
    c1, c2 = st.columns(2)
    c1.metric("Latest result in data", str(fresh["latest_result_date"]))
    c2.metric("Past fixtures without result", fresh["past_without_result"])
    if report is None:
        st.info("No ingest report found (data/reports/ingest_report.json). Run "
                "`uv run notadegen ingest` to create it.")
        return
    run = dd.run_summary(report)
    st.subheader("Latest ingest")
    st.markdown(f"- Ingest time (UTC): `{run.get('started_at_utc')}`\n"
                f"- Content hash: `{run.get('content_hash')}`\n"
                f"- Full hash: `{run.get('full_hash')}`\n"
                f"- Code version: `{run.get('code_version')}`")
    refs = run.get("source_refs") or {}
    if refs:
        st.caption("Source commits")
        st.table(pd.DataFrame([{"repository": k, "commit": v} for k, v in refs.items()]))
    st.subheader("Coverage by season")
    cov = dd.coverage_table(report)
    if cov.empty:
        st.info("The ingest report has no coverage table.")
    else:
        show_df(cov)
    st.subheader("Data issues by check")
    issues = dd.issues_table(report)
    if issues.empty:
        st.info("No data issues were recorded.")
    else:
        show_df(issues)
    st.caption("Reconciliation rules: final scores must agree across the two sources (a "
               "disagreement is an error and the result is excluded); dates come from the text "
               "source; kickoff times come from the JSON source.")


def heatmap(matrix, title: str) -> None:
    try:
        import altair as alt
    except ImportError:
        st.dataframe(dd.score_grid(matrix).map(lambda v: f"{v:.1%}"))
        return
    data = dd.grid_long(matrix)
    data["label"] = data["p"].map(lambda v: f"{v:.1%}")
    base = alt.Chart(data, title=title).encode(
        x=alt.X("away:O", title="Away goals"), y=alt.Y("home:O", title="Home goals"))
    rect = base.mark_rect().encode(color=alt.Color("p:Q", title="Probability"),
                                   tooltip=["home", "away", "label"])
    text = base.mark_text(fontSize=11).encode(text="label:N")
    st.altair_chart(rect + text)


def pick_fixture(df: pd.DataFrame, mode: str, now: pd.Timestamp):
    if mode == MODE_RETRO:
        seasons = dd.seasons_with_played(df)
        if not seasons:
            st.info("No played fixtures in the data.")
            return None
        season = st.selectbox("Season", seasons)
        fx = dd.played_fixtures(df, season).iloc[::-1]  # most recent first
    else:
        fx = dd.scheduled_fixtures(df, now)
        if fx.empty:
            st.info("No scheduled fixtures (without result and kicking off after now) exist in "
                    "the data. Nothing is invented: re-run the ingest when the source publishes "
                    "the fixture list.")
            return None
    labels = {r["fixture_id"]: dd.fixture_label(r) for _, r in fx.iterrows()}
    fid = st.selectbox("Fixture", list(labels), format_func=labels.get)
    return fid


def section_forecast(df: pd.DataFrame, key: tuple) -> None:
    st.header("Fixture forecast")
    models, frozen_hash, cfg_warnings = dd.load_models_config()
    for w in cfg_warnings:
        st.warning(w)
    mode = st.radio("Mode", [MODE_RETRO, MODE_SCHED], key="mode")
    now = pd.Timestamp.now(tz="UTC")
    fid = pick_fixture(df, mode, now)
    if fid is None:
        return
    if mode == MODE_RETRO:
        ctx = dd.retro_context(df, fid)
    else:
        ctx = dd.scheduled_context(df, fid, now)
        fresh = dd.freshness(df, now)
        if fresh["stale"]:
            st.error("STALE INPUTS: " + dd.freshness_message(fresh) + " Forecasts for "
                     "upcoming fixtures would ignore every result missing from the data.")
            if not st.checkbox("Show forecasts despite stale inputs"):
                st.info("Abstaining: no probabilities are shown while inputs are stale.")
                return
    if ctx.mode == "retrospective":
        st.warning(ctx.label)
    else:
        st.info(ctx.label)
    r = ctx.fixture.iloc[0]
    st.subheader(f"{r['home']} v {r['away']}")
    st.caption(f"Kickoff (UTC): {r['kickoff_utc']}  |  local day: {r['kickoff_date_local']}  |  "
               f"forecast cut-off: {ctx.cutoff}  |  model anchor: {ctx.anchor}")
    fits = fit_cached(key, ctx.anchor.isoformat(), json.dumps(models, sort_keys=True), ctx.train)
    table, mats, abstained = dd.forecast(fits, ctx.fixture)
    lim = dd.limitations(ctx)
    st.markdown(f"Training matches available before the anchor: **{lim['n_train']}**")
    for t in lim["thin"]:
        st.warning(f"Limitation: {t['team']} has only {t['recent_matches']} matches in the last "
                   f"{dd.RECENT_DAYS} days (for example a promoted side); its estimates lean on "
                   "priors and are less reliable.")
    for name, why in abstained.items():
        st.warning(f"Model {name} abstained: {why}")
    if table.empty:
        st.info("No model could produce a forecast for this fixture.")
        return
    show_df(dd.format_market_table(table))
    if frozen_hash is None:
        st.caption("Model configuration is not frozen: default parameters.")
    actual = dd.actual_result(ctx.fixture)
    if actual and ctx.mode == "retrospective":
        st.success(f"Actual result (not used by any model): {actual}")
    name = st.selectbox("Model for score and goal distributions", list(mats))
    heatmap(mats[name], f"Score distribution, {name} (0-6 goals)")
    dists = dd.goal_distributions(mats[name])
    c1, c2, c3 = st.columns(3)
    c1.caption("Total goals")
    c1.bar_chart(dists["total"])
    c2.caption(f"{r['home']} goals")
    c2.bar_chart(dists["home"])
    c3.caption(f"{r['away']} goals")
    c3.bar_chart(dists["away"])


def section_team(df: pd.DataFrame) -> None:
    st.header("Team history")
    teams = dd.team_options(df)
    if not teams:
        st.info("No teams in the data.")
        return
    name = st.selectbox("Team", list(teams))
    use_cut = st.checkbox("Only results available before a forecast cut-off (selected below)")
    cutoff = None
    if use_cut:
        cutoff = pd.Timestamp(st.selectbox("Cut-off date (UTC, midnight)", sorted(
            {d.isoformat() for d in pd.to_datetime(df["kickoff_date_local"]).dt.date},
            reverse=True)), tz="UTC")
    matches = dd.team_matches(df, teams[name], cutoff)
    if matches.empty:
        st.info("No played matches for this team in the selected range.")
        return
    st.subheader("Per-season summary")
    show_df(dd.season_summary(matches))
    st.subheader("Last 10 results")
    show_df(dd.last_results(matches, 10))
    st.subheader("Rolling goals for / against (10 matches)")
    st.line_chart(dd.rolling_goals(matches, 10))


def section_eval(base: Path, competition: str = "PL") -> None:
    st.header("Model evaluation")
    reports = {k: v for k, v in dd.load_eval_reports(base).items()
               if (dd.report_group(k).startswith("Champions")) == (competition == "CL")}
    if not reports:
        st.info("No evaluation reports found. Create them with "
                + ("`uv run notadegen cl-evaluate --split validation`." if competition == "CL"
                   else "`uv run notadegen evaluate --split dev` (also validation, test, "
                        "holdout_2026)."))
        return
    st.warning("Differences versus the naive baseline whose 95% interval includes zero are not "
               "evidence that a model is better. All figures are retrospective backtests.")
    groups = ["All"] + sorted({dd.report_group(k) for k in reports})
    pick = st.radio("Show", groups, horizontal=True, key="eval_group")
    if pick != "All":
        reports = {k: v for k, v in reports.items() if dd.report_group(k) == pick}
    for split, rep in reports.items():
        h = dd.eval_header(rep)
        with st.expander(f"Split: {split}", expanded=len(reports) == 1):
            st.markdown(f"- Fixtures: **{h['n_fixtures']}**; seasons: {', '.join(h['seasons'])}\n"
                        f"- Label: {h['label']}\n- Config hash: `{h['config_hash']}`\n"
                        f"- Test-set status: {h['test_set_status'] or 'not recorded'}")
            if any(h["abstentions"].values()):
                st.caption(f"Abstentions: {h['abstentions']}")
            st.caption("Mean [95% CI]; lower is better.")
            show_df(dd.metrics_table(rep))
            diffs = dd.diff_table(rep)
            if not diffs.empty:
                st.caption("Difference vs naive (negative = lower loss than naive).")
                show_df(diffs)
                n0 = len(dd.ci_includes_zero(rep))
                st.caption(f"{n0} model/metric differences have a CI that includes zero.")
            st.caption("Calibration: ECE (lower is better) and slope (1 is ideal).")
            show_df(dd.calibration_summary(rep))
            season_ll = dd.by_season_frame(rep)
            if not season_ll.empty:
                st.caption("1X2 log loss by season")
                st.line_chart(season_ll)
            st.caption("Observed base rates vs mean predicted probabilities")
            show_df(dd.base_rate_table(rep))


# --- Sprint 2: current-fixture intelligence ------------------------------------------------------
def load_inputs(key: tuple, as_of: pd.Timestamp):
    """Inputs as held now: history + latest football-data.org snapshot (if any)."""
    from notadegen.ledger import LedgerError
    from notadegen.prospective import build_inputs
    from notadegen.snapshots import SnapshotStore
    from notadegen.store import read_build

    db = Path(key[0])
    tables, run = read_build(db)
    if run is None:
        raise LedgerError("no ingest run recorded")
    return build_inputs(tables, run, SnapshotStore(db.parent), as_of.to_pydatetime())


def source_status(inputs) -> None:
    from notadegen.ingest.football_data_org import FootballDataOrgClient

    if inputs.source == "openfootball-only":
        st.warning("Current-season source: **openfootball only** (no football-data.org snapshot "
                   f"yet for {inputs.competition}). Add your API key and run "
                   f"`uv run notadegen fetch-current --competition {inputs.competition}`.")
    else:
        url = FootballDataOrgClient.url(f"competitions/{inputs.competition}/matches")
        snap = max((s for s in inputs.snapshots if s["source"] == url),
                   key=lambda s: s["observed_at_utc"])
        retrieved = pd.Timestamp(snap["observed_at_utc"])
        st.info(f"Current-season {inputs.competition} matches from **football-data.org**, "
                f"snapshot `{snap['snapshot_id'][:12]}` retrieved "
                f"{retrieved:%Y-%m-%d %H:%M:%S} UTC.")
    for e in inputs.errors:
        st.error("Inputs inadequate: " + e.removeprefix("error: "))
    for w in inputs.warnings:
        st.caption("Warning: " + w.removeprefix("warning: "))


def current_time(*, minute_precision: bool = True) -> pd.Timestamp:
    """Now, or NOTADEGEN_NOW for tests and demonstrations (flagged on screen)."""
    import os
    override = os.environ.get("NOTADEGEN_NOW")
    if override:
        st.warning(f"Simulated current time {override} (NOTADEGEN_NOW is set).")
        return pd.Timestamp(override).tz_convert("UTC")
    now = pd.Timestamp.now(tz="UTC")
    return now.floor("min" if minute_precision else "us")


def section_upcoming(key: tuple, base: Path) -> None:
    st.header("Upcoming fixtures")
    now = current_time(minute_precision=False)
    from notadegen.ledger import LedgerError
    try:
        inputs = load_inputs(key, now)
    except LedgerError as exc:
        st.error(f"Cannot assemble current inputs: {exc}.")
        return
    df = inputs.frame
    now = pd.Timestamp(inputs.as_of)
    source_status(inputs)
    days = st.slider("Days ahead", 1, 60, 14)
    up = intel.upcoming_table(df, now, days)
    post = intel.postponed_table(df[df["season"] == df["season"].max()])
    if not post.empty:
        with st.expander(f"Postponed / suspended / cancelled ({len(post)})"):
            show_df(post)
    if inputs.standings is not None and not inputs.standings.empty:
        with st.expander("Current standings (football-data.org)"):
            t = inputs.standings
            show_df(t[t["type"] == "TOTAL"][["position", "team", "played", "won", "draw",
                                             "lost", "goals_for", "goals_against", "points",
                                             "form"]])
    else:
        table = intel.standings_from_frame(df, df["season"].max(), now)
        if not table.empty:
            with st.expander("Current standings (computed from the results held)"):
                show_df(table)
                st.caption("Computed from the results in the inputs; may lag reality when "
                           "only openfootball data is available.")
    if up.empty:
        st.info(f"No fixtures without a result kick off in the next {days} days in the inputs. "
                "Nothing is invented: fetch current data or widen the window.")
        return
    query = st.text_input("Search club", key="pl_search", placeholder="e.g. Liverpool")
    up = intel.filter_fixtures(up, query)
    if up.empty:
        st.info("No fixture matches that search.")
        return
    labels = {r["fixture_id"]: f"{r['kickoff_utc']:%a %d %b %H:%M} UTC  {r['home']} v "
                               f"{r['away']}" for _, r in up.iterrows()}
    fid = st.selectbox("Fixture", list(labels), format_func=labels.get, key="upcoming_fixture")
    fx = up[up["fixture_id"] == fid].iloc[[0]]
    r = fx.iloc[0]
    from notadegen.prospective import pl_kickoff_issue
    kickoff_issue = pl_kickoff_issue(inputs, r)
    st.subheader(f"{r['home']} v {r['away']}")
    ko_note = " (time not confirmed)" if kickoff_issue else ""
    st.caption(f"Kickoff {r['kickoff_utc']} UTC{ko_note}; season {r['season']}. "
               f"Forecast cut-off: now ({now}).")
    anchor = now
    train = dd.available_before(df, anchor)
    models, warns = intel.model_configs()
    fit_key = key + (inputs.data_snapshot_id,)
    cfg_json = json.dumps(models, sort_keys=True)
    fits = None
    for w in warns:
        st.warning(w)

    tabs = st.tabs(["Forecast", "Form & ratings", "Schedule", "Team news & research"])
    with tabs[0]:
        if kickoff_issue:
            st.info(f"Abstaining: {kickoff_issue}.")
        elif inputs.errors and not st.checkbox(dd.OVERRIDE_LABEL, value=False,
                                               key="force_upcoming"):
            st.info("Abstaining: no probabilities are shown while inputs are inadequate.")
        else:
            if inputs.errors:
                st.warning(dd.OVERRIDE_WARNING)
            fits = fit_cached(fit_key, anchor.isoformat(), cfg_json, train)
            table, mats, abstained = dd.forecast(fits, fx)
            for name, why in abstained.items():
                st.warning(f"{name} abstained: {why}")
            if not table.empty:
                st.markdown("**Overview: range across models**")
                show_df(intel.model_spread(table))
                st.caption("A wide range means the models disagree; treat any single number "
                           "with caution.")
                show_df(dd.format_market_table(table))
                st.caption("v1 = frozen Baseline v1; v2.1 = defect fixes plus totals shrinkage "
                           "(see docs/model_versions.md). 90-minute statistical estimates, not "
                           "recommendations.")
                name = st.selectbox("Score distribution model", list(mats), key="up_model")
                heatmap(mats[name], f"Score distribution, {name}")
                dists = dd.goal_distributions(mats[name])
                c1, c2, c3 = st.columns(3)
                c1.caption("Total goals")
                c1.bar_chart(dists["total"])
                c2.caption(f"{r['home']} goals")
                c2.bar_chart(dists["home"])
                c3.caption(f"{r['away']} goals")
                c3.bar_chart(dists["away"])
            if any(fit.model is not None for fit in fits):
                reliability(base, train, fx, anchor)
    with tabs[1]:
        for side in ("home", "away"):
            tid, name = r[f"{side}_team_id"], r[side]
            st.markdown(f"**{name}**")
            ft = intel.form_table(train, tid, anchor)
            if ft.empty:
                st.info("No league results for this team before the cut-off.")
            else:
                show_df(ft)
            adj = intel.opponent_adjusted(train, tid, anchor)
            if adj:
                st.caption(f"Opponent-adjusted (last {adj['matches']} matches vs opponents' "
                           f"12-month averages): attack {adj['attack_vs_opp_avg']:+.2f} goals/"
                           f"game, defence {adj['defence_vs_opp_avg']:+.2f} (negative = "
                           "concedes less than opponents usually score).")
        h2h = intel.head_to_head(train, r["home_team_id"], r["away_team_id"], anchor)
        st.markdown("**Head-to-head (league)**")
        st.caption(intel.h2h_summary(h2h, r["home"]))
        if not h2h.empty:
            show_df(h2h)
        stats = load_match_stats(str(base))
        if not stats.empty:
            from notadegen.match_stats import team_recent_stats
            st.markdown("**Match statistics (research only, football-data.co.uk, imported by "
                        "you)**")
            for side in ("home", "away"):
                ts = team_recent_stats(stats, r[f"{side}_team_id"], anchor, n=5)
                if not ts.empty:
                    st.caption(r[side])
                    show_df(ts)
            st.caption("Shown for context only; never used by the forecasting models.")
        rt = (intel.ratings(fits, [r["home_team_id"], r["away_team_id"]])
              if fits is not None else pd.DataFrame())
        if inputs.errors and not st.session_state.get("force_upcoming"):
            st.caption("Model ratings are hidden while inputs are inadequate.")
        elif inputs.errors and not rt.empty:
            st.warning(dd.OVERRIDE_WARNING)
        if not rt.empty:
            names = {r["home_team_id"]: r["home"], r["away_team_id"]: r["away"]}
            rt["Team"] = rt.pop("team_id").map(names)
            st.caption("Model ratings at the cut-off")
            show_df(rt)
    with tabs[2]:
        rows = []
        for side in ("home", "away"):
            rc = intel.rest_and_congestion(df, r[f"{side}_team_id"], r["kickoff_utc"])
            rows.append({"Team": r[side], "Rest days": rc["rest_days"],
                         "League matches, last 14 days": rc["matches_14d"],
                         "League matches, last 28 days": rc["matches_28d"]})
        show_df(pd.DataFrame(rows))
        st.caption("League fixtures only: cup and European matches are not in the data, so "
                   "true rest may be shorter. Rest days count from the previous league kickoff.")
    with tabs[3]:
        ev = intel.evidence_view(base, r["home"], r["away"], r["kickoff_utc"].date())
        if all(v.empty for v in ev.values()):
            st.info("No research imported for this fixture. Nothing is assumed about injuries, "
                    "suspensions or lineups. Import source-linked notes with "
                    "`uv run notadegen import-research <file>` (template: "
                    "docs/research_import.md).")
        for status, label in (("confirmed", "Confirmed (official sources)"),
                              ("reported", "Reported (credible media, unconfirmed)"),
                              ("unverified", "Unverified")):
            if not ev[status].empty:
                st.markdown(f"**{label}**")
                st.dataframe(ev[status], hide_index=True, column_config={
                    "source_url": st.column_config.LinkColumn("Source")})
        st.caption("Research notes are context for the reader only. They are never used as "
                   "model inputs.")


@st.cache_data(show_spinner=False, ttl=600)
def load_match_stats(base: str) -> pd.DataFrame:
    from notadegen.match_stats import load
    try:
        return load(Path(base))
    except (OSError, ValueError):
        return pd.DataFrame()


def reliability(base: Path, train: pd.DataFrame, fx: pd.DataFrame, anchor) -> None:
    st.markdown("**Reliability indicators**")
    r = fx.iloc[0]
    counts = dd.recent_counts(train, [r["home_team_id"], r["away_team_id"]], anchor)
    latest = train["kickoff_utc"].max()
    st.markdown(f"- Fit input pool: {len(train)} eligible results. Latest kickoff: {latest}.\n"
                f"- Results in the pool over the last {dd.RECENT_DAYS} days: {r['home']} "
                f"{counts[r['home_team_id']]}, {r['away']} {counts[r['away_team_id']]}")
    for t, n in counts.items():
        if n < dd.MIN_RECENT_MATCHES:
            st.warning(f"{r['home'] if t == r['home_team_id'] else r['away']}: only {n} recent "
                       "top-flight matches; estimates rely on the promoted-team prior.")
    reps = dd.load_eval_reports(base)
    val = reps.get("validation")
    if val:
        st.caption("Retrospective validation (2023/24-2024/25) 1X2 log loss: " + ", ".join(
            f"{m} {res['logloss_1x2']['mean']:.3f}" for m, res in val["models"].items()))
    st.caption("Known limits: team-strength models beat naive rates on 1X2 but not reliably on "
               "total goals or BTTS (docs/evaluation.md).")


def section_ledger(base: Path, competition: str = "PL") -> None:
    st.header("Prospective ledger")
    st.markdown("Genuine prospective forecasts: frozen before kickoff in an append-only, "
                "hash-chained ledger and scored only after the result is observed. This is "
                "separate from retrospective backtests (Model evaluation) and from the "
                "previously frozen Baseline v1 test run.")
    last = dd.read_json(Path(base) / "reports" / "last_run.json")
    if last:
        msg = (f"Last scheduled run {last.get('started_at_utc', '?')[:19]} UTC: "
               f"{'OK' if last.get('ok') else 'problems'}")
        (st.caption if last.get("ok") else st.warning)(msg + "".join(
            f"; {e}" for e in last.get("errors", [])[:3]))
    ov = intel.ledger_overview(base, competition)
    if not ov["exists"]:
        st.info("No ledger yet. Record forecasts with `uv run notadegen collect` "
                "(see docs/prospective.md for horizons and scheduling).")
        return
    if ov["ok"]:
        st.success(f"Ledger integrity verified: {ov['n_records']} records, head "
                   f"`{ov['head']}`.")
    else:
        st.error(f"Ledger integrity check FAILED: {ov['message']}. Do not use these results.")
        return
    if "counts" in ov:
        show_df(ov["counts"])
    scored = ov["scored"]
    n = 0 if scored.empty else scored["fixture_id"].nunique()
    st.metric("Resolved fixtures with forecasts", n)
    if n == 0:
        st.info("No forecast has a recorded outcome yet. Metrics appear after matches finish "
                "and `uv run notadegen record-outcomes` (or `collect`) runs.")
    else:
        from notadegen.ledger import Ledger
        from notadegen.prospective import prospective_summary
        summ = prospective_summary(Ledger(Path(base) / "ledger" / "forecasts.jsonl"),
                                   n_boot=300)
        for rep in summ["by_cohort"]:
            if rep["competition"] != competition:
                continue
            with st.expander(f"{rep['horizon']} · {rep['policy']} · {rep['code_fingerprint']} · "
                             f"{rep['n_fixtures']} shared fixtures", expanded=True):
                if rep["models"]:
                    if rep["n_fixtures"] < 100:
                        st.warning("Small sample. Model rankings and intervals are uncertain.")
                    show_df(dd.metrics_table(rep))
                    st.caption("Calibration (ECE, slope)")
                    show_df(dd.calibration_summary(rep))
                else:
                    st.info("No shared resolved fixtures across models in this cohort.")
                    by_model = rep["resolved_fixtures_by_model"]
                    show_df(pd.DataFrame({"Model": list(by_model),
                                          "Resolved fixtures": list(by_model.values())}))
    st.subheader("Recorded forecasts")
    show_df(intel.ledger_table(ov["forecasts"]))


def section_limits() -> None:
    st.header("Limitations & warnings")
    st.markdown("""
- **Retrospective backtests, not prospective.** Files were downloaded after the fact. Results are
  treated as available only after kickoff + 2h30 + 30 min (or end of day if the time is
  unknown), and later corrections cannot be reconstructed.
- **Results-only models.** No lineups, injuries, expected goals or odds enter any model.
  Imported research notes are shown for context only and kept apart from model inputs.
- **Rest and congestion** count league matches only; cup and European games are not in the data.
- **football-data.org integration** is tested on synthetic files in CI. The owner reported a
  successful live run on 2026-12-09 (380 fixtures); `notadegen audit-current` checks live data
  against history. Free-tier scores can be delayed.
- **Champions League** results are a separate retrospective backtest (CL v1, 90-minute scores).
  There are no live CL forecasts and no tie-advancement model yet.
- **Promoted teams.** Sides with little recent top-flight data rely on priors and are flagged.
- **Source lag.** The openfootball current-season files may trail real life by days or weeks.
- **Time zones.** Kickoffs are assumed to be Europe/London local time; conflicts between sources
  are reconciled by fixed rules and recorded as data issues.
- **Model assumptions.** Poisson and Dixon-Coles assume independent, stable scoring rates with
  time decay; Elo assumes a single strength rating per team and a log-linear goal mapping.
- **Scope.** Paper-only research. Nothing here is advice of any kind.
""")


def sidebar_status(base: Path) -> None:
    """Health at a glance on every page: local files only, no network calls."""
    icon = {"ok": "🟢", "warn": "🟠", "info": "⚪"}
    st.sidebar.markdown("**Status**")
    override = os.environ.get("NOTADEGEN_NOW")
    now = pd.Timestamp(override).tz_convert("UTC") if override else pd.Timestamp.now(tz="UTC")
    for label, text, level in dd.status_summary(base, now.to_pydatetime()):
        st.sidebar.caption(f"{icon[level]} {label}: {text}")


def main() -> None:
    st.set_page_config(page_title="NotADegen", layout="wide")
    comp_label = st.sidebar.radio("Competition", list(COMPETITIONS), key="competition",
                                  horizontal=True)
    competition = COMPETITIONS[comp_label]
    st.title(f"NotADegen: {comp_label} forecasting research")
    base = dd.data_dir()
    path = dd.db_path(base)
    if not path.exists():
        st.error(f"No database found at {path}. Create it first.")
        st.code("uv run notadegen ingest", language="bash")
        st.caption("Use `uv run notadegen --data-dir <dir> ingest` for another location "
                   "(or set NOTADEGEN_DATA_DIR).")
        st.caption(FOOTER)
        st.stop()
    key = dd.db_key(path)
    st.sidebar.caption(f"Data: {base}")
    sidebar_status(base)
    sections = SECTIONS if competition == "PL" else CL_SECTIONS
    section = st.sidebar.radio("Section", sections,
                               key="section" if competition == "PL" else "section_CL")
    if competition == "CL":
        if section == "Upcoming fixtures":
            cl_section.section_cl_upcoming(base, current_time(), show_df, heatmap)
        elif section == "Data coverage & freshness":
            cl_section.section_cl_data(base, show_df)
        elif section == "Model evaluation":
            section_eval(base, "CL")
        elif section == "Prospective ledger":
            section_ledger(base, "CL")
        else:
            section_limits()
        st.divider()
        st.caption(FOOTER)
        return
    df = load_frame(key)
    if section == "Upcoming fixtures":
        section_upcoming(key, base)
    elif section == "Data coverage & freshness":
        section_coverage(df, base)
    elif section == "Fixture forecast":
        section_forecast(df, key)
    elif section == "Team history":
        section_team(df)
    elif section == "Model evaluation":
        section_eval(base)
    elif section == "Prospective ledger":
        section_ledger(base)
    else:
        section_limits()
    st.divider()
    st.caption(FOOTER)


main()
