"""Presentation layer for the dashboard: page styling, header, stat tiles and Altair charts.

Pure presentation. Nothing here computes forecasts or metrics; it only draws numbers that
``dashboard_data`` and the evaluation reports already hold.

Colours follow a validated categorical palette (the reference palette of the dataviz method:
blue, orange, aqua, yellow, magenta, green, violet, red, in that fixed order) so that the same
model keeps the same colour on every chart. The naive baseline is always neutral grey. Every
chart has tooltips and a table next to it, so identity never rests on colour alone.
"""

from __future__ import annotations

import html

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

# --- palette -----------------------------------------------------------------------------------
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2",
          "#ec4647"]
NEUTRAL = "#9c9c9c"
SEQ_LOW, SEQ_HIGH = "#e6f0fc", "#0e3d7e"  # one-hue blue ramp for magnitude (heatmap)
# Fixed model -> colour so a model never changes colour between charts or pages.
MODEL_COLORS = {
    "naive": NEUTRAL,
    "poisson": SERIES[0],
    "dixon_coles": SERIES[1],
    "elo": SERIES[2],
    "elo_cl": SERIES[2],
    "elo_global": SERIES[3],
    "elo_cl_noassoc": SERIES[4],
    "ensemble": SERIES[6],
}
OUTCOME_COLORS = {"Home": SERIES[0], "Draw": NEUTRAL, "Away": SERIES[1]}
INK_ON_MARK = "#141414"  # labels sitting on a filled mark (>= 4.5:1 on every fill used)


def model_color(name: str) -> str:
    base = name.split(" ")[0].split("(")[0].strip()
    if base in MODEL_COLORS:
        return MODEL_COLORS[base]
    spare = [c for c in SERIES if c not in MODEL_COLORS.values()] or SERIES
    return spare[sum(map(ord, base)) % len(spare)]


def default_model_index(models) -> int:
    """Default pick for per-model views: the first team model, not the naive baseline."""
    models = list(models)
    return next((i for i, m in enumerate(models) if not m.startswith("naive")), 0)


def model_scale(models) -> alt.Scale:
    models = list(dict.fromkeys(models))
    return alt.Scale(domain=models, range=[model_color(m) for m in models])


# --- page chrome -------------------------------------------------------------------------------
CSS = """
<style>
/* Layout: a calmer, narrower reading column on very wide screens. */
.block-container {padding-top: 3.6rem; padding-bottom: 3rem; max-width: 1240px;}
h1, h2, h3 {letter-spacing: -0.01em;}
h2 {margin-top: 0.4rem;}

/* Header band */
.nad-hero {
  border-radius: 18px; padding: 1.6rem 1.8rem 1.4rem; margin: 0 0 1.4rem 0;
  color: #f5faf7;
  background:
    radial-gradient(1200px 300px at 85% -40%, rgba(255,255,255,0.14), transparent 60%),
    repeating-linear-gradient(90deg, rgba(255,255,255,0.035) 0 64px, transparent 64px 128px),
    linear-gradient(135deg, #0f3d31 0%, #155a47 55%, #1d6f58 100%);
  box-shadow: 0 10px 30px -18px rgba(15, 61, 49, 0.7);
}
.nad-hero .kicker {font-size: 0.78rem; letter-spacing: 0.12em; text-transform: uppercase;
  opacity: 0.8; font-weight: 600;}
.nad-hero .title {font-size: clamp(1.6rem, 3.2vw, 2.4rem); font-weight: 750; line-height: 1.15;
  margin: 0.25rem 0 0.4rem;}
.nad-hero .sub {font-size: 1rem; opacity: 0.88; max-width: 60ch; margin: 0;}
.nad-chips {margin-top: 0.9rem; display: flex; flex-wrap: wrap; gap: 0.4rem;}
.nad-chip {font-size: 0.78rem; padding: 0.18rem 0.6rem; border-radius: 999px;
  background: rgba(255,255,255,0.13); border: 1px solid rgba(255,255,255,0.22);}

/* Section intro line under each page heading */
.nad-lede {color: rgba(128,128,128,0.95); margin: -0.4rem 0 1rem; max-width: 75ch;}

/* Stat tiles */
[data-testid="stMetric"] {
  border: 1px solid rgba(128,128,128,0.22); border-radius: 14px;
  padding: 0.85rem 1rem 0.7rem; background: rgba(128,128,128,0.045);
}
[data-testid="stMetricLabel"] p {font-size: 0.82rem; opacity: 0.8;}
[data-testid="stMetricValue"] {font-size: clamp(1.35rem, 2.4vw, 2rem);}

/* Match card */
.nad-match {display: grid; grid-template-columns: 1fr auto 1fr; align-items: center;
  gap: 1rem; border: 1px solid rgba(128,128,128,0.22); border-radius: 16px;
  padding: 1rem 1.2rem; margin: 0.4rem 0 0.8rem;}
.nad-match .team {font-size: clamp(1.05rem, 2.2vw, 1.45rem); font-weight: 700;}
.nad-match .home {text-align: right;}
.nad-match .vs {font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.1em;
  opacity: 0.6; text-align: center;}
.nad-match .meta {grid-column: 1 / -1; text-align: center; font-size: 0.85rem; opacity: 0.7;}
.nad-swatch {display: inline-block; width: 0.7rem; height: 0.7rem; border-radius: 3px;
  margin: 0 0.35rem 0 0.1rem; vertical-align: -1px;}

/* Sidebar */
section[data-testid="stSidebar"] .nad-brand {font-weight: 800; font-size: 1.25rem;
  letter-spacing: -0.01em; margin-bottom: 0.1rem;}
section[data-testid="stSidebar"] .nad-brand span {color: #1d8a6c;}
section[data-testid="stSidebar"] .nad-tag {font-size: 0.8rem; opacity: 0.7; margin-bottom: 0.6rem;}

/* Tabs and expanders a touch roomier */
.stTabs [data-baseweb="tab-list"] {gap: 0.25rem;}
[data-testid="stExpander"] details {border-radius: 12px;}

/* Footer */
.nad-footer {margin-top: 2rem; padding-top: 1rem; border-top: 1px solid rgba(128,128,128,0.2);
  font-size: 0.82rem; opacity: 0.75;}

@media (max-width: 640px) {
  .block-container {padding-left: 1rem; padding-right: 1rem;}
  .nad-hero {padding: 1.2rem 1.1rem;}
  .nad-match {grid-template-columns: 1fr; text-align: center;}
  .nad-match .home {text-align: center;}
}
</style>
"""


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def _e(text) -> str:
    return html.escape(str(text))


def hero(kicker: str, title: str, subtitle: str, chips: list[str] | None = None) -> None:
    chip_html = "".join(f'<span class="nad-chip">{_e(c)}</span>' for c in chips or [])
    st.markdown(
        f'<div class="nad-hero" role="banner"><div class="kicker">{_e(kicker)}</div>'
        f'<div class="title">{_e(title)}</div><p class="sub">{_e(subtitle)}</p>'
        f'<div class="nad-chips">{chip_html}</div></div>', unsafe_allow_html=True)


def lede(text: str) -> None:
    st.markdown(f'<p class="nad-lede">{_e(text)}</p>', unsafe_allow_html=True)


def sidebar_brand(tagline: str) -> None:
    st.sidebar.markdown(f'<div class="nad-brand">NotA<span>Degen</span></div>'
                        f'<div class="nad-tag">{_e(tagline)}</div>', unsafe_allow_html=True)


def footer(text: str) -> None:
    st.markdown(f'<div class="nad-footer">{_e(text)}</div>', unsafe_allow_html=True)


def match_card(home: str, away: str, meta: str) -> None:
    st.markdown(
        f'<div class="nad-match"><div class="team home">{_e(home)}</div>'
        f'<div class="vs">v</div><div class="team away">{_e(away)}</div>'
        f'<div class="meta">{_e(meta)}</div></div>', unsafe_allow_html=True)


def show_chart(chart: alt.Chart) -> None:
    st.altair_chart(chart, width="stretch")


# --- forecast charts ---------------------------------------------------------------------------
def outcome_bars(table: pd.DataFrame) -> alt.Chart:
    """Home / draw / away probability per model as one 100% bar each, labelled in place."""
    rows = []
    for _, r in table.iterrows():
        start = 0.0
        for label, col in (("Home", "P(home)"), ("Draw", "P(draw)"), ("Away", "P(away)")):
            p = float(r[col])
            rows.append({"Model": r["Model"], "Outcome": label, "p": p,
                         # 0.003 inset each side leaves a visible gap between segments
                         "x0": start + 0.003, "x1": start + p - 0.003,
                         "mid": start + p / 2, "label": f"{p:.0%}" if p >= 0.07 else ""})
            start += p
    data = pd.DataFrame(rows)
    order = list(table["Model"])
    y = alt.Y("Model:N", sort=order, title=None, axis=alt.Axis(labelFontSize=12, labelPadding=8))
    base = alt.Chart(data)
    bars = base.mark_bar(cornerRadius=4, height={"band": 0.72}).encode(
        x=alt.X("x0:Q", scale=alt.Scale(domain=[0, 1]), title=None,
                axis=alt.Axis(format="%", tickCount=5, grid=False)),
        x2="x1:Q", y=y,
        color=alt.Color("Outcome:N", scale=alt.Scale(domain=list(OUTCOME_COLORS),
                                                     range=list(OUTCOME_COLORS.values())),
                        legend=alt.Legend(orient="top", title=None, symbolType="square")),
        tooltip=[alt.Tooltip("Model:N"), alt.Tooltip("Outcome:N"),
                 alt.Tooltip("p:Q", title="Probability", format=".1%")])
    text = base.mark_text(fontSize=12, fontWeight=600, color=INK_ON_MARK).encode(
        x="mid:Q", y=y, text="label:N")
    return (bars + text).properties(height=alt.Step(38))


def score_heatmap(matrix: np.ndarray, title: str, home: str = "Home", away: str = "Away",
                  n: int = 7) -> alt.Chart:
    g = np.asarray(matrix)[:n, :n]
    data = pd.DataFrame([{"home": h, "away": a, "p": float(g[h, a])}
                         for h in range(n) for a in range(n)])
    data["label"] = data["p"].map(lambda v: f"{v:.1%}" if v >= 0.005 else "")
    data["score"] = data["home"].astype(str) + "-" + data["away"].astype(str)
    hi = float(data["p"].max()) or 1.0
    base = alt.Chart(data, title=alt.Title(title, anchor="start", fontSize=14)).encode(
        x=alt.X("away:O", title=f"{away} goals", axis=alt.Axis(orient="top", labelAngle=0)),
        y=alt.Y("home:O", title=f"{home} goals"))
    rect = base.mark_rect(cornerRadius=3, stroke=None).encode(
        color=alt.Color("p:Q", title="Probability",
                        scale=alt.Scale(range=[SEQ_LOW, SEQ_HIGH], domain=[0, hi]),
                        legend=alt.Legend(format="%", orient="right", gradientLength=180)),
        tooltip=[alt.Tooltip("score:N", title=f"Score ({home}-{away})"),
                 alt.Tooltip("p:Q", title="Probability", format=".2%")])
    text = base.mark_text(fontSize=11).encode(
        text="label:N",
        color=alt.condition(alt.datum.p > hi * 0.55, alt.value("#ffffff"),
                            alt.value(INK_ON_MARK)))
    return (rect + text).properties(height=330)


def goal_bars(frame: pd.DataFrame, title: str, color: str = SERIES[0]) -> alt.Chart:
    data = frame.reset_index().rename(columns={frame.index.name or "index": "Goals"})
    order = list(data["Goals"])
    return alt.Chart(data, title=alt.Title(title, anchor="start", fontSize=13)).mark_bar(
        cornerRadiusTopLeft=4, cornerRadiusTopRight=4, color=color, width={"band": 0.7}).encode(
        x=alt.X("Goals:N", sort=order, title=None, axis=alt.Axis(labelAngle=0)),
        y=alt.Y("Probability:Q", title=None, axis=alt.Axis(format="%", tickCount=4)),
        tooltip=[alt.Tooltip("Goals:N"),
                 alt.Tooltip("Probability:Q", format=".1%")]).properties(height=190)


def goal_distribution_row(dists: dict, home: str, away: str) -> None:
    c1, c2, c3 = st.columns(3)
    with c1:
        show_chart(goal_bars(dists["total"], "Total goals", NEUTRAL))
    with c2:
        show_chart(goal_bars(dists["home"], f"{home} goals", OUTCOME_COLORS["Home"]))
    with c3:
        show_chart(goal_bars(dists["away"], f"{away} goals", OUTCOME_COLORS["Away"]))


def forecast_tiles(table: pd.DataFrame) -> None:
    """Headline range across models: the low-high spread, not one falsely precise number."""
    cols = st.columns(5)
    for c, (label, col) in zip(cols, (("Home win", "P(home)"), ("Draw", "P(draw)"),
                                      ("Away win", "P(away)"), ("Over 2.5 goals", "P(over 2.5)"),
                                      ("Both teams score", "P(BTTS)")), strict=True):
        lo, hi = table[col].min(), table[col].max()
        value = f"{lo:.0%}" if round(lo, 2) == round(hi, 2) else f"{lo * 100:.0f}–{hi:.0%}"
        c.metric(label, value, help="Lowest to highest across the models shown.")


# --- evaluation charts -------------------------------------------------------------------------
DIFF_METRICS = {"logloss_1x2": "1X2 log loss", "rps_1x2": "1X2 RPS",
                "logloss_total": "Total goals log loss", "logloss_btts": "BTTS log loss"}


def diff_frame(report: dict, baseline: str = "naive") -> pd.DataFrame:
    rows = []
    for model, res in (report.get("models") or {}).items():
        if model == baseline:
            continue
        for key, label in DIFF_METRICS.items():
            d = (res.get(key) or {}).get(f"diff_vs_{baseline}")
            if not d:
                continue
            lo, hi = d["ci95"]
            verdict = ("Better than naive" if hi < 0 else "Worse than naive" if lo > 0
                       else "Not distinguishable")
            rows.append({"Model": model, "Metric": label, "diff": d["mean"], "lo": lo, "hi": hi,
                         "Verdict": verdict})
    return pd.DataFrame(rows)


def diff_charts(report: dict) -> list[tuple[str, alt.Chart]]:
    """Per metric: difference in loss vs the naive baseline with 95% intervals (left of zero
    is better). One small chart per metric, laid out in a responsive grid by the caller."""
    data = diff_frame(report)
    if data.empty:
        return []
    models = list(dict.fromkeys(data["Model"]))
    shapes = alt.Scale(domain=["Better than naive", "Not distinguishable", "Worse than naive"],
                       range=["circle", "diamond", "triangle-up"])
    out = []
    for metric in DIFF_METRICS.values():
        d = data[data["Metric"] == metric]
        if d.empty:
            continue
        span = float(max(abs(d["lo"]).max(), abs(d["hi"]).max())) * 1.15 or 0.01
        base = alt.Chart(d)
        y = alt.Y("Model:N", title=None, sort=models,
                  axis=alt.Axis(labelFontSize=12, labelPadding=6, ticks=False, domain=False))
        x = alt.X("lo:Q", title="Difference in loss vs naive (negative = better)",
                  scale=alt.Scale(domain=[-span, span]),
                  axis=alt.Axis(format="+.3~f", tickCount=5, titleFontWeight=400))
        tooltip = [alt.Tooltip("Model:N"), alt.Tooltip("Metric:N"),
                   alt.Tooltip("diff:Q", title="Mean difference", format="+.4f"),
                   alt.Tooltip("lo:Q", title="95% CI low", format="+.4f"),
                   alt.Tooltip("hi:Q", title="95% CI high", format="+.4f"),
                   alt.Tooltip("Verdict:N")]
        color = alt.Color("Model:N", scale=model_scale(models), legend=None)
        zero = base.mark_rule(strokeDash=[4, 3], color=NEUTRAL, strokeWidth=1.5).encode(
            x=alt.datum(0))
        ci = base.mark_rule(strokeWidth=3, strokeCap="round").encode(
            x=x, x2="hi:Q", y=y, color=color, tooltip=tooltip)
        pt = base.mark_point(filled=True, size=110, opacity=1).encode(
            x="diff:Q", y=y, color=color, tooltip=tooltip,
            shape=alt.Shape("Verdict:N", scale=shapes, legend=None))
        chart = alt.layer(zero, ci, pt, title=alt.Title(metric, anchor="start", fontSize=14))
        out.append((metric, chart.properties(height=alt.Step(38))))
    return out


def show_diff_grid(report: dict) -> bool:
    charts = diff_charts(report)
    if charts:
        st.caption("Marker: ● better than naive (interval entirely below zero) · ◆ not "
                   "distinguishable (interval crosses zero) · ▲ worse than naive.")
    for i in range(0, len(charts), 2):
        cols = st.columns(2)
        for col, (_, chart) in zip(cols, charts[i:i + 2], strict=False):
            with col:
                show_chart(chart)
    return bool(charts)


def reliability_frame(report: dict, key: str) -> pd.DataFrame:
    rows = []
    for model, res in (report.get("models") or {}).items():
        for b in ((res.get("calibration") or {}).get(key) or {}).get("table") or []:
            if b.get("n"):
                rows.append({"Model": model, "Predicted": b["mean_pred"],
                             "Observed": b["obs_rate"], "Matches": b["n"]})
    return pd.DataFrame(rows)


def reliability_chart(report: dict, key: str, label: str) -> alt.Chart | None:
    data = reliability_frame(report, key)
    if data.empty:
        return None
    models = list(dict.fromkeys(data["Model"]))
    hi = float(max(data["Predicted"].max(), data["Observed"].max(), 0.1)) * 1.05
    hi = min(1.0, round(hi + 0.05, 1))
    diag = alt.Chart(pd.DataFrame({"a": [0, hi], "b": [0, hi]})).mark_line(
        strokeDash=[4, 3], color=NEUTRAL, strokeWidth=1.5).encode(x="a:Q", y="b:Q")
    enc = dict(
        x=alt.X("Predicted:Q", title=f"Predicted P({label.lower()})",
                scale=alt.Scale(domain=[0, hi]), axis=alt.Axis(format="%")),
        y=alt.Y("Observed:Q", title="Observed frequency", scale=alt.Scale(domain=[0, hi]),
                axis=alt.Axis(format="%")),
        color=alt.Color("Model:N", scale=model_scale(models),
                        legend=alt.Legend(orient="top", title=None)),
        tooltip=[alt.Tooltip("Model:N"), alt.Tooltip("Predicted:Q", format=".1%"),
                 alt.Tooltip("Observed:Q", format=".1%"), alt.Tooltip("Matches:Q")])
    line = alt.Chart(data).mark_line(strokeWidth=2).encode(**enc)
    dots = alt.Chart(data).mark_circle(opacity=1, stroke="white", strokeWidth=1).encode(
        size=alt.Size("Matches:Q", legend=None, scale=alt.Scale(range=[40, 260])), **enc)
    return alt.layer(diag, line, dots).properties(height=340)


def season_chart(frame: pd.DataFrame) -> alt.Chart | None:
    if frame.empty:
        return None
    data = frame.reset_index(names="Season").melt("Season", var_name="Model",
                                                  value_name="Log loss")
    models = list(frame.columns)
    enc = dict(x=alt.X("Season:N", title=None, axis=alt.Axis(labelAngle=0)),
               y=alt.Y("Log loss:Q", scale=alt.Scale(zero=False), title="1X2 log loss"),
               color=alt.Color("Model:N", scale=model_scale(models),
                               legend=alt.Legend(orient="top", title=None)),
               tooltip=["Season:N", "Model:N", alt.Tooltip("Log loss:Q", format=".4f")])
    return (alt.Chart(data).mark_line(strokeWidth=2).encode(**enc)
            + alt.Chart(data).mark_circle(size=70, opacity=1).encode(**enc)).properties(
        height=260)


def rolling_chart(frame: pd.DataFrame) -> alt.Chart | None:
    if frame.empty:
        return None
    data = frame.reset_index(names="Date").melt("Date", var_name="Series", value_name="Goals")
    colors = alt.Scale(domain=["Goals for", "Goals against"], range=[SERIES[0], SERIES[1]])
    hover = alt.selection_point(fields=["Date"], nearest=True, on="pointerover",
                                empty=False, clear="pointerout")
    base = alt.Chart(data).encode(x=alt.X("Date:T", title=None))
    lines = base.mark_line(strokeWidth=2).encode(
        y=alt.Y("Goals:Q", title="Goals per match (10-match average)"),
        color=alt.Color("Series:N", scale=colors, legend=alt.Legend(orient="top", title=None)))
    rule = base.mark_rule(color=NEUTRAL).encode(
        opacity=alt.condition(hover, alt.value(0.6), alt.value(0)),
        tooltip=[alt.Tooltip("Date:T"), alt.Tooltip("Series:N"),
                 alt.Tooltip("Goals:Q", format=".2f")]).add_params(hover)
    pts = lines.mark_circle(size=60).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)))
    return alt.layer(lines, rule, pts).properties(height=300)


def season_points_chart(summary: pd.DataFrame) -> alt.Chart | None:
    """League points per season (a partial current season is drawn lighter and labelled)."""
    if summary.empty or not {"Season", "Pts", "P"} <= set(summary.columns):
        return None
    data = summary[["Season", "Pts", "P", "W", "D", "L", "GD"]].copy() if {
        "W", "D", "L", "GD"} <= set(summary.columns) else summary[["Season", "Pts", "P"]].copy()
    full = int(data["P"].max())
    data["Status"] = np.where(data["P"] < full, "In progress", "Complete")
    order = sorted(data["Season"])
    tooltip = [alt.Tooltip(c) for c in data.columns if c != "Status"]
    return alt.Chart(data).mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4,
                                    width={"band": 0.75}).encode(
        x=alt.X("Season:N", sort=order, title=None, axis=alt.Axis(labelAngle=-45)),
        y=alt.Y("Pts:Q", title="League points"),
        color=alt.Color("Status:N", scale=alt.Scale(domain=["Complete", "In progress"],
                                                    range=[SERIES[0], "#9dc8f7"]),
                        legend=alt.Legend(orient="top", title=None)),
        tooltip=tooltip).properties(height=240)


def legend_swatch(color: str, label: str) -> str:
    return f'<span class="nad-swatch" style="background:{color}"></span>{_e(label)}'
