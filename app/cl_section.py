"""Champions League pages of the dashboard (upcoming fixtures, data status).

Every probability here is a 90-minute score forecast from a frozen CL model version, except the
qualification table, which is a separate, approximate tie simulation (notadegen.cl.ties).
"""

from __future__ import annotations

from pathlib import Path

import dashboard_data as dd
import intel_data as intel
import pandas as pd
import streamlit as st
import ui

from notadegen.cl.live import CL_MODEL_SETS


@st.cache_resource(show_spinner="Fitting Champions League models...", ttl=900, max_entries=16)
def load_view(base: str, minute: str, days: int, version: str, stamp: tuple):
    from notadegen.cl.live import cl_dashboard_view
    return cl_dashboard_view(Path(base), pd.Timestamp(minute).to_pydatetime(),
                             days_ahead=days, version=version)


def _stamp(base: Path) -> tuple:
    """Changes when the CL inputs change, so cached views are rebuilt."""
    out = []
    for p in (base / "cl" / "cl_matches.csv", base / "cl" / "domestic_matches.csv",
              base / "raw" / "manifest.jsonl", base / "reports" / "cl_ingest.json"):
        try:
            stat = p.stat()
            out.append((stat.st_ino, stat.st_mtime_ns, stat.st_size))
        except FileNotFoundError:
            out.append(None)
    return tuple(out)


def section_cl_upcoming(base: Path, now: pd.Timestamp, show_df, heatmap) -> None:
    st.header("Champions League: upcoming fixtures")
    if not (base / "cl" / "cl_matches.csv").exists():
        st.info("No Champions League history loaded yet. Run `uv run notadegen cl-ingest`, then "
                "`uv run notadegen fetch-current --competition CL` for current fixtures.")
        return
    c1, c2 = st.columns([1, 1])
    version = c1.selectbox("Model version", list(CL_MODEL_SETS), index=len(CL_MODEL_SETS) - 1,
                           help="cl_v1: CL-only models. cl_v2: adds a global Elo using "
                                "domestic-league results (docs/champions_league.md).")
    days = c2.slider("Days ahead", 1, 60, 21, key="cl_days")
    from notadegen.ledger import LedgerError
    try:
        view = load_view(str(base), now.isoformat(), days, version, _stamp(base))
    except (LedgerError, FileNotFoundError, ValueError) as exc:
        st.error(f"Cannot assemble Champions League inputs: {exc}")
        return
    inputs = view.inputs
    if inputs.source == "openfootball-only":
        st.warning("No football-data.org Champions League snapshot yet: the CL history has no "
                   "current-season fixtures. Run `uv run notadegen fetch-current --competition "
                   "CL`.")
    else:
        snap = inputs.snapshots[1] if len(inputs.snapshots) > 1 else inputs.snapshots[-1]
        st.info(f"Champions League source: **football-data.org**, retrieved "
                f"{str(snap['observed_at_utc'])[:16]} UTC.")
    st.caption(f"Model input cutoff {inputs.as_of:%Y-%m-%d %H:%M:%S} UTC.")
    for e in inputs.errors:
        st.error("Inputs inadequate: " + e.removeprefix("error: "))
    for w in inputs.warnings:
        st.caption("Warning: " + w.removeprefix("warning: "))
    for name, why in view.model_errors.items():
        st.warning(f"{name} abstained: {why}")

    if inputs.standings is not None and not inputs.standings.empty:
        with st.expander("League-phase table (football-data.org)"):
            t = inputs.standings
            t = t[t["type"] == "TOTAL"] if "type" in t else t
            cols = [c for c in ["position", "team", "played", "won", "draw", "lost",
                                "goals_for", "goals_against", "points"] if c in t]
            show_df(t[cols])

    up = view.fixtures
    if up.empty:
        st.info(f"No Champions League fixtures without a result in the next {days} days in the "
                "inputs. Nothing is invented: fetch current data or widen the window.")
        return
    query = st.text_input("Search club", key="cl_search", placeholder="e.g. Arsenal")
    shown = intel.filter_fixtures(up, query)
    if shown.empty:
        st.info("No fixture matches that search.")
        return
    labels = {r["fixture_id"]: f"{r['kickoff_utc']:%a %d %b %H:%M} UTC  {r['round']}  "
                               f"{r['home']} v {r['away']}" for _, r in shown.iterrows()}
    fid = st.selectbox("Fixture", list(labels), format_func=labels.get, key="cl_fixture")
    r = shown[shown["fixture_id"] == fid].iloc[0]
    ui.match_card(r["home"], r["away"], f"{r['round']} · {r['kickoff_utc']:%a %d %b %Y, %H:%M} UTC")
    leg = "" if pd.isna(r.get("leg")) else f", leg {int(r['leg'])}"
    venue = " Neutral venue." if bool(r.get("neutral")) else ""
    st.caption(f"{r['round']}{leg}. Kickoff {r['kickoff_utc']} UTC.{venue} Model version "
               f"{view.version} (`{view.config_hash}`).")

    tabs = st.tabs(["90-minute forecast", "Qualification", "Form & head-to-head"])
    with tabs[0]:
        if inputs.errors and not st.checkbox(dd.OVERRIDE_LABEL, value=False, key="cl_force"):
            st.info("Abstaining: no probabilities are shown while inputs are inadequate.")
        else:
            if inputs.errors:
                st.warning(dd.OVERRIDE_WARNING)
            rows = view.forecasts
            if not rows.empty:
                rows = rows[rows["fixture_id"] == fid]
            table = intel.market_table_from_rows(rows)
            if table.empty:
                st.info("No model produced a forecast for this fixture.")
            else:
                spread = intel.model_spread(table)
                st.markdown("**Overview: range across models**")
                ui.forecast_tiles(table)
                ui.show_chart(ui.outcome_bars(table))
                with st.expander("Range across models (table)"):
                    show_df(spread)
                st.caption("90-minute result only (extra time and penalties excluded). "
                           "Statistical estimates from retrospective-tuned frozen models, not "
                           "recommendations.")
                with st.expander("All markets by model (table)", expanded=True):
                    show_df(dd.format_market_table(table))
                name = st.selectbox("Score distribution model", list(table["Model"]),
                                    index=ui.default_model_index(table["Model"]),
                                    key="cl_model")
                m = view.matrices.get((fid, name))
                if m is not None:
                    heatmap(m, f"90-minute score distribution, {name}", r["home"], r["away"])
                    ui.goal_distribution_row(dd.goal_distributions(m), r["home"], r["away"])
    with tabs[1]:
        tie = view.ties[view.ties["tie_id"] == r.get("tie_id")] if not view.ties.empty and \
            pd.notna(r.get("tie_id")) else pd.DataFrame()
        if inputs.errors and not st.session_state.get("cl_force"):
            st.info("Abstaining: qualification probabilities are built from the same forecasts, "
                    "so none are shown while inputs are inadequate.")
        elif tie.empty:
            st.info("League-phase match: no tie to qualify from. Qualification probabilities "
                    "are shown for knockout ties and the final only.")
        elif tie.iloc[0].get("note"):
            st.info(f"Not computed: {tie.iloc[0]['note']}.")
        else:
            if inputs.errors:
                st.warning(dd.OVERRIDE_WARNING)
            t = tie.iloc[0]
            cols = [c for c in tie.columns if c.startswith("p_advance_a::")]
            out = pd.DataFrame({"Model": [c.split("::", 1)[1] for c in cols],
                                f"P({t['club_a']} advances)": [t[c] for c in cols]})
            out[f"P({t['club_b']} advances)"] = 1 - out.iloc[:, 1]
            for c in out.columns[1:]:
                out[c] = out[c].map(lambda v: "n/a" if pd.isna(v) else f"{v:.0%}")
            if t.get("leg1_score"):
                st.caption(f"First leg: {t['club_a']} {t['leg1_score']} {t['club_b']}.")
            show_df(out)
            st.warning("Approximation: combines the 90-minute forecasts with extra time at one "
                       "third of the 90-minute scoring rates and penalties as 50/50. These "
                       "assumptions are not fitted or validated (docs/champions_league.md). "
                       "This is a different quantity from the 90-minute probabilities.")
    with tabs[2]:
        frame = inputs.frame
        for side in ("home", "away"):
            tid = r[f"{side}_team_id"]
            past = frame[((frame["home_team_id"] == tid) | (frame["away_team_id"] == tid))
                         & frame["fthg"].notna() & (frame["kickoff_utc"] < now)]
            past = past.sort_values("kickoff_utc", ascending=False).head(8)
            st.markdown(f"**{r[side]}**: last {len(past)} Champions League matches")
            if past.empty:
                st.caption("No earlier CL matches in the data (newcomer).")
            else:
                show_df(pd.DataFrame({
                    "Date": past["kickoff_utc"].dt.strftime("%Y-%m-%d"),
                    "Round": past["round"], "Home": past["home"],
                    "90'": [f"{int(h)}-{int(a)}" for h, a in zip(past["fthg"], past["ftag"],
                                                                 strict=True)],
                    "Away": past["away"]}))
        h2h = intel.head_to_head(frame, r["home_team_id"], r["away_team_id"], now)
        st.markdown("**Head-to-head (Champions League, 90-minute scores)**")
        st.caption(intel.h2h_summary(h2h, r["home"]))
        if not h2h.empty:
            show_df(h2h)
        st.caption("Domestic-league form is not shown: only CL results are loaded for display. "
                   "Lineups, injuries and match statistics are not available on the free data "
                   "plan and are never assumed.")


def section_cl_data(base: Path, show_df) -> None:
    st.header("Champions League: data & freshness")
    rep = dd.read_json(base / "reports" / "cl_ingest.json")
    if rep is None:
        st.info("No CL history ingested. Run `uv run notadegen cl-ingest`.")
    else:
        st.markdown(f"- History: **{rep['n_matches']}** matches, {len(rep['seasons'])} seasons "
                    f"({rep['seasons'][0]} to {rep['seasons'][-1]}), {rep['n_teams']} clubs\n"
                    f"- Source: openfootball/champions-league (CC0), content hash "
                    f"`{rep['content_hash'][:16]}`")
        issues = pd.DataFrame(rep.get("issues", []))
        if not issues.empty:
            st.caption("Parse and consistency issues")
            show_df(issues)
    dom = dd.read_json(base / "reports" / "cl_domestic_ingest.json")
    if dom is None:
        st.info("No domestic-league data: CL v2's global Elo abstains. Run "
                "`uv run notadegen cl-ingest-domestic`.")
    else:
        st.markdown(f"- Domestic leagues for CL v2: **{dom.get('n_matches')}** matches, "
                    f"{dom.get('n_cl_clubs_matched')} CL clubs matched; source "
                    f"{', '.join(dom.get('source_urls', []))}")
        st.caption("The pinned domestic source ends on 2026-09-20, so CL v2's global Elo "
                   "abstains on current fixtures (30-day freshness rule). Rerunning "
                   "`cl-ingest-domestic` cannot add newer results from that unchanged source.")
    audit = dd.read_json(base / "reports" / "current_audit_CL.json")
    if audit and "summary" in audit:
        st.caption("Latest live audit (`audit-current --competition CL`)")
        show_df(pd.DataFrame([audit["summary"]]).astype(str).T.rename(columns={0: "value"}))
