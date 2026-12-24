"""Presentation layer for the dashboard: page styling, header, stat tiles and Altair charts.

Pure presentation. Nothing here computes forecasts or metrics; it only draws numbers that
``dashboard_data`` and the evaluation reports already hold.

The look follows the front page in ``site/``. Outcome colours (green, grey, orange) are the same
in both places. Model colours follow a validated categorical palette (the reference palette of
the dataviz method: blue, orange, aqua, yellow, magenta, green, violet, red, in that fixed order)
so that the same model keeps the same colour on every chart. The naive baseline is always neutral
grey. Every chart has tooltips and a table next to it, so identity never rests on colour alone.
"""

from __future__ import annotations

import base64
import html
from pathlib import Path

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

# --- palette -----------------------------------------------------------------------------------
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2",
          "#ec4647"]
NEUTRAL = "#9c9c9c"
SEQ_LOW, SEQ_HIGH = "#e8f0e8", "#1d5a33"  # one-hue green ramp for magnitude (heatmap)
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
# Home, draw and away as on the front page, in mid tones that hold on light and dark pages.
OUTCOME_COLORS = {"Home": "#439660", "Draw": "#a7aea3", "Away": "#e07a35"}
VERDICT_COLORS = {"Better than naive": "#439660", "Not distinguishable": "#8d958a",
                  "Worse than naive": "#e07a35"}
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
/* Same rules as site/style.css: plain page, one type family, thin lines, real photographs. */
:root {--tight: "Sofia Sans Extra Condensed", "Arial Narrow", sans-serif;
  --rule: rgba(128,136,124,0.45);}
.block-container {padding-top: 3.6rem; padding-bottom: 3rem; max-width: 1240px;}
.stApp h1, .stApp h2, .stApp h3 {letter-spacing: -0.005em; line-height: 1; text-wrap: balance;}

/* Photo band */
.nad-photo {position: relative; overflow: hidden; margin: 0 0 1.8rem; color: #fff;
  background-color: #2c3a26; background-size: cover; height: clamp(250px, 30vw, 380px);}
.nad-photo > div {position: absolute; inset: auto 0 0; padding: 1.2rem 1.6rem 1.4rem;}
.nad-photo.keeper > div {left: 33%; padding-left: 0;}
.nad-photo.dusk > div {inset: 0 0 auto;}
.nad-photo.keeper {background-position: 0 82%;}
.nad-photo.dusk {background-position: 50% 45%;}
.nad-photo.net {background-position: 50% 38%;}
.nad-photo::before {content: ""; position: absolute; inset: 0;}
.nad-photo.dusk::before {background: linear-gradient(#20262bb8, #20262b00 75%);}
.nad-photo.net::before {background: linear-gradient(80deg, #0a140fd9 25%, #0a140f00 70%);}
.nad-photo .title {font: 800 clamp(2.1rem, 3.3vw, 2.85rem)/0.95 var(--tight); max-width: 15em;
  text-wrap: balance;}
.nad-photo .sub {font-size: 1.05rem; line-height: 1.4; margin: 0.6rem 0 0; max-width: 46ch;}

/* Line under a page heading */
.nad-lede {font-size: 1.2rem; line-height: 1.45; margin: 0 0 1.2rem; max-width: 62ch;}

/* Numbers */
[data-testid="stMetric"] {border-top: 1px solid var(--rule); padding: 0.7rem 0 0.4rem;}
[data-testid="stMetricValue"], [data-testid="stMetricValue"] * {font-family: var(--tight);
  font-weight: 800; line-height: 1.05; font-variant-numeric: tabular-nums;}

/* Match */
.nad-match {display: grid; grid-template-columns: 1fr auto 1fr; align-items: baseline;
  gap: 0 1.2rem; border-top: 3px solid currentColor; border-bottom: 1px solid var(--rule);
  padding: 1rem 0 0.9rem; margin: 0.6rem 0 1rem;}
.nad-match .team {font: 800 clamp(1.9rem, 4.4vw, 3.6rem)/1 var(--tight);}
.nad-match .home {text-align: right;}
.nad-match .vs {opacity: 0.7;}
.nad-match .meta {grid-column: 1 / -1; text-align: center; margin-top: 0.5rem; opacity: 0.75;}
.nad-swatch {display: inline-block; width: 0.7rem; height: 0.7rem;
  margin: 0 0.35rem 0 0.1rem; vertical-align: -1px;}

/* Sidebar: section names as a plain list, the current one underlined */
section[data-testid="stSidebar"] {border-right: 1px solid var(--rule);}
.nad-brand {font: 800 2rem/1 var(--tight);}
.nad-tag {opacity: 0.75; margin: 0.2rem 0 0.4rem;}
section[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) p {font-weight: 700;
  text-decoration: underline; text-decoration-thickness: 3px; text-underline-offset: 5px;}

/* Footer */
.nad-footer {margin-top: 2.4rem; padding-top: 1rem; border-top: 3px solid currentColor;
  font-size: 0.9rem; max-width: none;}
.nad-footer a {color: inherit !important;}

@media (max-width: 640px) {
  .block-container {padding-left: 1rem; padding-right: 1rem;}
  .nad-photo {height: 400px;}
  .nad-photo > div {padding: 1rem;}
  .nad-photo.keeper {background-size: auto 125%; background-position: 14% 100%;}
  .nad-photo.keeper > div {inset: 0 0 auto; padding: 1rem;}
  .nad-photo.net {background-position: 62% 50%;}
  .nad-photo.net::before {background: linear-gradient(#0a140f00 30%, #0a140fd9 75%);}
  .nad-match {gap: 0 0.6rem;}
}
</style>
"""

# Photographs, all credited where they are shown. Sources and licence notes: site/README.md.
PHOTO_DIR = Path(__file__).resolve().parents[1] / "site" / "img"
PHOTOS = {
    "keeper": ("alone.jpg", "Alone", "Chris Eason",
               "https://www.flickr.com/photos/mister-e/4946437998"),
    "net": ("net.jpg", "IMG_3445", "Spi Cgil Emilia-Romagna",
            "https://www.flickr.com/photos/51572740@N07/15112602877"),
    "dusk": ("pitch.jpg", "Bentley sports field", "Ryan Bowse",
             "https://www.flickr.com/photos/ryanbowse/4288082345"),
}
CC_BY = "https://creativecommons.org/licenses/by/2.0/"


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def _e(text) -> str:
    return html.escape(str(text))


@st.cache_data(show_spinner=False)
def _photo_uri(filename: str) -> str | None:
    """The photo as a data URI, or None when the site folder was not deployed."""
    try:
        raw = (PHOTO_DIR / filename).read_bytes()
    except OSError:
        return None
    return "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")


def photo_band(photo: str, title: str, subtitle: str) -> None:
    """A wide photograph with a headline. Without the file it falls back to a plain dark band."""
    uri = _photo_uri(PHOTOS[photo][0])
    style = f" style=\"background-image:url('{uri}')\"" if uri else ""
    st.markdown(
        f'<div class="nad-photo {_e(photo)}"{style}><div><div class="title">{_e(title)}</div>'
        f'<p class="sub">{_e(subtitle)}</p></div></div>', unsafe_allow_html=True)


def lede(text: str) -> None:
    st.markdown(f'<p class="nad-lede">{_e(text)}</p>', unsafe_allow_html=True)


def sidebar_brand(tagline: str) -> None:
    st.sidebar.markdown(f'<div class="nad-brand">NotADegen</div>'
                        f'<div class="nad-tag">{_e(tagline)}</div>', unsafe_allow_html=True)


def footer(text: str, photo: str | None = None) -> None:
    credit = ""
    if photo and _photo_uri(PHOTOS[photo][0]):
        _, name, author, url = PHOTOS[photo]
        credit = (f' Photo: <a href="{_e(url)}">{_e(name)}</a> by {_e(author)}, '
                  f'<a href="{CC_BY}">CC BY 2.0</a>, cropped.')
    st.markdown(f'<div class="nad-footer">{_e(text)}{credit}</div>', unsafe_allow_html=True)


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
    bars = base.mark_bar(height={"band": 0.72}).encode(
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
    rect = base.mark_rect(stroke=None).encode(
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
        color=color, width={"band": 0.7}).encode(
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
    verdicts = list(VERDICT_COLORS)
    shapes = alt.Scale(domain=verdicts, range=["circle", "diamond", "triangle-up"])
    colors = alt.Scale(domain=verdicts, range=list(VERDICT_COLORS.values()))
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
        color = alt.Color("Verdict:N", scale=colors, legend=None)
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
    return alt.Chart(data).mark_bar(width={"band": 0.75}).encode(
        x=alt.X("Season:N", sort=order, title=None, axis=alt.Axis(labelAngle=-45)),
        y=alt.Y("Pts:Q", title="League points"),
        color=alt.Color("Status:N", scale=alt.Scale(domain=["Complete", "In progress"],
                                                    range=[OUTCOME_COLORS["Home"], "#a9cfb4"]),
                        legend=alt.Legend(orient="top", title=None)),
        tooltip=tooltip).properties(height=240)


def legend_swatch(color: str, label: str) -> str:
    return f'<span class="nad-swatch" style="background:{color}"></span>{_e(label)}'
