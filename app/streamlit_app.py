"""Local dashboard for NotADegen: data coverage, fixture forecasts, team history, evaluation.

Run with ``uv run streamlit run app/streamlit_app.py``. Paper-only statistical research.
Thin UI layer: all data and model logic lives in ``dashboard_data``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dashboard_data as dd  # noqa: E402

SECTIONS = ["Data coverage & freshness", "Fixture forecast", "Team history",
            "Model evaluation", "Limitations & warnings"]
MODE_RETRO = "Historical example (retrospective)"
MODE_SCHED = "Scheduled fixtures (2026/27)"
FOOTER = "Paper-only statistical research. Not betting advice."


@st.cache_data(show_spinner="Loading database...")
def load_frame(key: tuple) -> pd.DataFrame:
    return dd.build_frame(dd.load_tables(Path(key[0])))


@st.cache_resource(show_spinner="Fitting models...")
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


def section_eval(base: Path) -> None:
    st.header("Model evaluation")
    reports = dd.load_eval_reports(base)
    if not reports:
        st.info("No evaluation reports found. Create them with "
                "`uv run notadegen evaluate --split dev` (also validation, test, holdout_2026).")
        return
    st.warning("Differences versus the naive baseline whose 95% interval includes zero are not "
               "evidence that a model is better. All figures are retrospective backtests.")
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


def section_limits() -> None:
    st.header("Limitations & warnings")
    st.markdown("""
- **Retrospective backtests, not prospective.** Files were downloaded after the fact. Results are
  treated as available only after kickoff + 2h30 + 30 min (or end of day if the time is
  unknown), and later corrections cannot be reconstructed.
- **Results-only data.** No lineups, injuries, expected goals or odds are used.
- **Promoted teams.** Sides with little recent top-flight data rely on priors and are flagged.
- **Source lag.** The openfootball current-season files may trail real life by days or weeks.
- **Time zones.** Kickoffs are assumed to be Europe/London local time; conflicts between sources
  are reconciled by fixed rules and recorded as data issues.
- **Model assumptions.** Poisson and Dixon-Coles assume independent, stable scoring rates with
  time decay; Elo assumes a single strength rating per team and a log-linear goal mapping.
- **Scope.** Paper-only research. Nothing here is advice of any kind.
""")


def main() -> None:
    st.set_page_config(page_title="NotADegen", layout="wide")
    st.title("NotADegen: Premier League forecasting research")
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
    section = st.sidebar.radio("Section", SECTIONS, key="section")
    df = load_frame(key)
    if section == SECTIONS[0]:
        section_coverage(df, base)
    elif section == SECTIONS[1]:
        section_forecast(df, key)
    elif section == SECTIONS[2]:
        section_team(df)
    elif section == SECTIONS[3]:
        section_eval(base)
    else:
        section_limits()
    st.divider()
    st.caption(FOOTER)


main()
