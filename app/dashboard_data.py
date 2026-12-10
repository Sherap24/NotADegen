"""Pure data and forecasting helpers for the local dashboard (no Streamlit, no DuckDB at import).

Everything the UI shows is computed here so it can be unit-tested without a browser.
Paper-only statistical research: nothing here recommends or evaluates wagers.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from notadegen.availability import RETRO_V1, forecast_time_for
from notadegen.evaluation.protocol import config_hash, load_config
from notadegen.matches import available_before, match_frame, played
from notadegen.models import MODEL_NAMES, build_model
from notadegen.models.base import markets, match_dates

# Same as notadegen.store.DB_NAME; repeated here so this module does not import duckdb.
DB_NAME = "notadegen.duckdb"
EVAL_SPLITS = ("dev", "validation", "test", "holdout_2026")
HORIZON = timedelta(hours=24)
RECENT_DAYS = 400
MIN_RECENT_MATCHES = 10
STALE_DAYS = 7

RETRO_LABEL = ("Retrospective: data downloaded after the fact; only results final before the "
               "cut-off are used.")

MARKET_COLUMNS = ["Model", "P(home)", "P(draw)", "P(away)", "Exp. home goals",
                  "Exp. away goals", "P(over 1.5)", "P(over 2.5)", "P(over 3.5)", "P(BTTS)"]

METRIC_LABELS = {
    "logloss_1x2": "Log loss 1X2",
    "brier_1x2": "Brier 1X2",
    "rps_1x2": "RPS 1X2",
    "logloss_total": "Total-goals log loss",
    "logloss_btts": "BTTS log loss",
    "brier_over_2_5": "Over 2.5 Brier",
    "logloss_exact_score": "Exact-score log loss",
}
CALIBRATION_LABELS = {"p_home": "Home win", "p_draw": "Draw", "p_away": "Away win",
                      "p_over_2_5": "Over 2.5 goals", "p_btts": "Both teams score"}
OBSERVED_KEYS = {"p_home": "home", "p_draw": "draw", "p_away": "away",
                 "p_over_2_5": "over_2_5", "p_btts": "btts"}


# --- locations and files -----------------------------------------------------------------------
def data_dir() -> Path:
    return Path(os.environ.get("NOTADEGEN_DATA_DIR") or "data")


def db_path(base: Path | None = None) -> Path:
    return (base or data_dir()) / DB_NAME


def db_key(path: Path) -> tuple[str, int, int]:
    """Cache key that changes whenever the database file is rebuilt."""
    st = Path(path).stat()
    return (str(Path(path).resolve()), st.st_mtime_ns, st.st_size)


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_ingest_report(base: Path | None = None) -> dict | None:
    return read_json((base or data_dir()) / "reports" / "ingest_report.json")


def load_eval_reports(base: Path | None = None) -> dict[str, dict]:
    """Retrospective reports: frozen Baseline v1 under the split name, Baseline v2 as
    '<split> (v2)'."""
    out = {}
    for split in EVAL_SPLITS:
        for sfx, label in (("", split), ("_baseline_v2", f"{split} (v2)"),
                           ("_baseline_v2_1", f"{split} (v2.1)")):
            rep = read_json((base or data_dir()) / "reports" / f"eval_{split}{sfx}.json")
            if rep is not None:
                out[label] = rep
    for split in ("dev", "validation", "test"):  # Champions League, separate model set
        for sfx, ver in (("", "CL v1"), ("_cl_v2", "CL v2")):
            rep = read_json((base or data_dir()) / "reports" / f"cl_eval_{split}{sfx}.json")
            if rep is not None:
                out[f"Champions League {split} ({ver})"] = rep
    return out


def report_group(label: str) -> str:
    """Model set of an evaluation report label from ``load_eval_reports``."""
    if label.startswith("Champions League"):
        return "Champions League (CL v2)" if label.endswith("(CL v2)") else \
            "Champions League (CL v1)"
    if label.endswith("(v2.1)"):
        return "Premier League v2.1"
    if label.endswith("(v2)"):
        return "Premier League v2 (superseded)"
    return "Premier League v1 (frozen)"


def _age(then: datetime, now: datetime) -> str:
    mins = int((now - then).total_seconds() // 60)
    if mins < 0:
        return "in the future (check the clock)"
    if mins < 120:
        return f"{mins} min ago"
    if mins < 48 * 60:
        return f"{mins // 60} h ago"
    return f"{mins // 1440} days ago"


OVERRIDE_LABEL = ("Research/debug override: show forecasts despite inadequate inputs "
                  "(display only; never recorded in the ledger)")
OVERRIDE_WARNING = ("Research/debug override is ON: inputs failed the checks listed above, so "
                    "these probabilities are not valid forecasts. The ledger and scheduled "
                    "collection still abstain.")


def windows_task_state(task: str = "NotADegenCollect", runner=None) -> str | None:
    """'enabled', 'disabled' or 'not registered' from the local Task Scheduler (read-only
    ``schtasks /Query``); None when not on Windows or the query cannot run."""
    import subprocess
    import sys
    if runner is None:
        if sys.platform != "win32":
            return None

        def runner(args):
            return subprocess.run(args, capture_output=True, timeout=5, check=False)
    try:
        r = runner(["schtasks", "/Query", "/TN", task, "/XML"])
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return "not registered"
    xml = r.stdout.decode("utf-16", "replace") if r.stdout[:2] in (b"\xff\xfe", b"\xfe\xff") \
        else r.stdout.decode("utf-8", "replace")
    settings = xml.split("<Settings>", 1)[-1].split("</Settings>", 1)[0]
    return "disabled" if "<Enabled>false</Enabled>" in settings else "enabled"


def _reason_tag(reasons: list[str]) -> str:
    text = " ".join(reasons)
    if "without a result" in text:
        return "results incomplete"
    if "resembles" in text or "identity" in text:
        return "club identity unresolved"
    if " old" in text or "stale" in text:
        return "data stale"
    return "inputs inadequate"


def status_summary(base: Path, now: datetime, *, task_state=windows_task_state
                   ) -> list[tuple[str, str, str]]:
    """(label, text, level) rows for the sidebar; level is ok, warn or info. Reads local files
    (and, on Windows, the scheduled task's state) only and never contacts any service.

    The rows are deliberately separate: the last run is history and does not show that the task
    is still scheduled; retrieval freshness says nothing about whether results are complete;
    forecast readiness comes from the last run's input checks."""
    from notadegen.snapshots import SnapshotStore

    rows: list[tuple[str, str, str]] = []
    last = read_json(Path(base) / "reports" / "last_run.json")
    if last is None:
        rows.append(("Last scheduled run", "never run on this data folder", "info"))
    else:
        when = datetime.fromisoformat(str(last.get("started_at_utc")))
        stale = (now - when).total_seconds() > 2 * 3600
        state = "completed" if last.get("ok") else "skipped" if last.get("skipped") \
            else "failed"
        rows.append(("Last scheduled run", f"{state} {_age(when, now)} (a past run, not proof "
                     "the task is still scheduled)",
                     "ok" if state == "completed" and not stale else "warn"))
    ts = task_state()
    if ts is not None:
        rows.append(("Windows task", {"enabled": "registered and enabled",
                                      "disabled": "registered but DISABLED",
                                      "not registered": "NOT registered"}[ts],
                     "ok" if ts == "enabled" else "warn"))
    try:
        snaps = [x for x in SnapshotStore(base).list()
                 if "api.football-data.org" in x.source_url and not x.is_synthetic]
    except (OSError, ValueError):
        snaps = []
    if snaps:
        newest = max(x.observed_at_utc for x in snaps)
        hours = (now - newest).total_seconds() / 3600
        rows.append(("Live data retrieved", f"{_age(newest, now)} (retrieval only, not "
                     "result completeness)", "ok" if hours < 6 else "warn"))
    else:
        rows.append(("Live data retrieved", "no football-data.org snapshot yet", "info"))
    if last is not None:
        blocked = last.get("blocked_competitions") or {}
        for comp, steps in (last.get("competitions") or {}).items():
            coll = steps.get("collect") if isinstance(steps, dict) else None
            reasons = blocked.get(comp) or (coll or {}).get("abstain_reasons") or []
            if reasons:
                rows.append((f"{comp} forecast readiness", f"BLOCKED at last run: "
                             f"{_reason_tag(reasons)} (forecasts abstain)", "warn"))
            elif coll is None:
                rows.append((f"{comp} forecast readiness", "unknown: no collection at last run",
                             "warn"))
            else:
                rows.append((f"{comp} forecast readiness", "inputs passed checks at last run",
                             "ok"))
    cl = (Path(base) / "cl" / "cl_matches.csv").exists()
    rows.append(("Champions League", "history loaded" if cl else "not loaded (cl-ingest)",
                 "ok" if cl else "info"))
    return rows


def load_tables(path: Path) -> dict[str, list[dict]]:
    from notadegen.store import read_tables  # imports duckdb, so only when a DB exists

    return read_tables(path)


def build_frame(tables: dict[str, list[dict]]) -> pd.DataFrame:
    """Match frame under the retrospective availability rule (see docs/availability.md)."""
    return match_frame(tables, RETRO_V1)


def load_models_config(path: Path | None = None) -> tuple[list[dict], str | None, list[str]]:
    """(model configs, frozen config hash or None, warnings)."""
    try:
        cfg = load_config(path) if path else load_config()
        models = list(cfg["models"])
        warnings = []
        if cfg.get("config_hash") != config_hash(models):
            warnings.append("config/models.json was edited after freezing (hash mismatch).")
        return models, cfg.get("config_hash"), warnings
    except (OSError, ValueError, KeyError, TypeError):
        models = [{"model": m} for m in MODEL_NAMES]
        return models, None, ["The model configuration is not frozen (config/models.json is "
                              "missing or unreadable): default model parameters are used."]


# --- coverage and freshness --------------------------------------------------------------------
def _as_dict(v) -> dict:
    if isinstance(v, dict):
        return v
    try:
        out = json.loads(v) if isinstance(v, str) else {}
    except ValueError:
        return {}
    return out if isinstance(out, dict) else {}


def run_summary(report: dict | None) -> dict:
    if not report:
        return {}
    run = report.get("run") or {}
    return {"started_at_utc": run.get("started_at_utc"),
            "source_refs": _as_dict(run.get("source_refs")),
            "content_hash": run.get("content_hash"), "full_hash": report.get("full_hash"),
            "code_version": run.get("code_version")}


def coverage_table(report: dict | None) -> pd.DataFrame:
    rows = (report or {}).get("coverage") or []
    return pd.DataFrame(rows)


def issues_table(report: dict | None) -> pd.DataFrame:
    counts = (report or {}).get("issues_by_check") or {}
    rows = []
    for key, n in counts.items():
        check, _, sev = str(key).partition(":")
        rows.append({"check": check, "severity": sev or "-", "count": int(n)})
    return pd.DataFrame(rows, columns=["check", "severity", "count"])


def effective_kickoff(df: pd.DataFrame) -> pd.Series:
    """Kickoff time, or local match day at 00:00 UTC when the time is unknown."""
    return match_dates(df)


def freshness(df: pd.DataFrame, now: pd.Timestamp) -> dict:
    """Source-lag figures computed from the data itself."""
    now = pd.Timestamp(now)
    now = now.tz_localize("UTC") if now.tzinfo is None else now.tz_convert("UTC")
    pl = played(df)
    latest = pd.to_datetime(pl["kickoff_date_local"]).max() if len(pl) else pd.NaT
    overdue = df[df["fthg"].isna() & (df["result_available_utc"] < now)]
    newest_season = max(df["season"]) if len(df) else None
    by_season = overdue.groupby("season").size().to_dict()
    days = None if pd.isna(latest) else max(0, (now.normalize() - latest.tz_localize("UTC")).days)
    stale = bool(len(overdue) > 0 or days is None or days > STALE_DAYS)
    return {"latest_result_date": None if pd.isna(latest) else latest.date(),
            "days_since": days, "past_without_result": int(len(overdue)),
            "overdue_by_season": {k: int(v) for k, v in by_season.items()},
            "newest_season": newest_season, "stale": stale}


def freshness_message(f: dict) -> str:
    latest = f["latest_result_date"]
    if latest is None:
        return "The data contains no results at all."
    return (f"Latest result in the data: {latest} ({f['days_since']} days ago). "
            f"{f['past_without_result']} past fixtures have no result yet (source lag).")


# --- fixtures and forecast contexts -------------------------------------------------------------
def fixture_label(row: pd.Series) -> str:
    return f"{row['kickoff_date_local']}  {row['home']} v {row['away']}"


def seasons_with_played(df: pd.DataFrame) -> list[str]:
    return sorted(played(df)["season"].unique(), reverse=True)


def played_fixtures(df: pd.DataFrame, season: str) -> pd.DataFrame:
    return played(df[df["season"] == season]).reset_index(drop=True)


def scheduled_fixtures(df: pd.DataFrame, now: pd.Timestamp) -> pd.DataFrame:
    """Fixtures present in the data with no result whose kickoff is after ``now``."""
    now = pd.Timestamp(now)
    now = now.tz_localize("UTC") if now.tzinfo is None else now.tz_convert("UTC")
    m = df["fthg"].isna() & (effective_kickoff(df) > now)
    return df[m].reset_index(drop=True)


@dataclass
class Context:
    mode: str
    fixture: pd.DataFrame  # one-row frame
    cutoff: pd.Timestamp
    anchor: pd.Timestamp
    train: pd.DataFrame
    label: str


def _row(df: pd.DataFrame, fixture_id: str) -> pd.DataFrame:
    out = df[df["fixture_id"] == fixture_id]
    if out.empty:
        raise KeyError(fixture_id)
    return out.iloc[[0]]


def retro_context(df: pd.DataFrame, fixture_id: str, horizon: timedelta = HORIZON) -> Context:
    fx = _row(df, fixture_id)
    r = fx.iloc[0]
    kick = None if pd.isna(r["kickoff_utc"]) else r["kickoff_utc"].to_pydatetime()
    local_day = pd.Timestamp(r["kickoff_date_local"]).date()
    cutoff = pd.Timestamp(forecast_time_for(kick, local_day, r["kickoff_tz"], horizon))
    anchor = cutoff.floor("D")
    return Context("retrospective", fx, cutoff, anchor, available_before(df, anchor),
                   RETRO_LABEL)


def scheduled_context(df: pd.DataFrame, fixture_id: str, now: pd.Timestamp) -> Context:
    now = pd.Timestamp(now)
    now = now.tz_localize("UTC") if now.tzinfo is None else now.tz_convert("UTC")
    anchor = now.floor("h")  # stable cache key; training uses results available before it
    label = ("Scheduled fixture: forecast cut-off is now; results available before the cut-off "
             "are used. Inputs may be stale.")
    return Context("scheduled", _row(df, fixture_id), anchor, anchor,
                   available_before(df, anchor), label)


# --- model fitting and forecasts ---------------------------------------------------------------
@dataclass
class FitResult:
    name: str
    cfg: dict
    model: object | None
    error: str | None


def model_name(cfg: dict) -> str:
    return cfg.get("label", cfg["model"])


def fit_models(train: pd.DataFrame, anchor: pd.Timestamp, cfgs: list[dict]) -> list[FitResult]:
    out = []
    for cfg in cfgs:
        try:
            model = build_model({k: v for k, v in cfg.items() if k != "label"})
            model.fit(train, anchor)
            out.append(FitResult(model_name(cfg), cfg, model, None))
        except (ValueError, FloatingPointError, KeyError, TypeError) as exc:
            out.append(FitResult(model_name(cfg), cfg, None, str(exc)))
    return out


def forecast(fits: list[FitResult], fixture: pd.DataFrame) -> tuple[pd.DataFrame, dict, dict]:
    """(market table, {model: score matrix 16x16}, {model: abstain reason})."""
    rows, mats, abstained = [], {}, {}
    for f in fits:
        if f.model is None:
            abstained[f.name] = f.error or "model could not be fitted"
            continue
        try:
            m = f.model.predict_matrix(fixture)
        except (ValueError, FloatingPointError, RuntimeError) as exc:
            abstained[f.name] = str(exc)
            continue
        mk = markets(m)
        mats[f.name] = m[0]
        rows.append([f.name, mk.p_home[0], mk.p_draw[0], mk.p_away[0], mk.exp_home[0],
                     mk.exp_away[0], mk.over(1.5)[0], mk.over(2.5)[0], mk.over(3.5)[0],
                     mk.p_btts[0]])
    return pd.DataFrame(rows, columns=MARKET_COLUMNS), mats, abstained


def format_market_table(table: pd.DataFrame) -> pd.DataFrame:
    out = table.copy()
    for c in MARKET_COLUMNS[1:]:
        out[c] = out[c].map(lambda v, c=c: f"{v:.2f}" if c.startswith("Exp") else f"{v:.1%}")
    return out


def score_grid(matrix: np.ndarray, n: int = 7) -> pd.DataFrame:
    """Probabilities of home goals (rows) x away goals (columns) for 0..n-1."""
    g = pd.DataFrame(matrix[:n, :n])
    g.index = pd.Index(range(n), name="Home goals")
    g.columns = pd.Index(range(n), name="Away goals")
    return g


def grid_long(matrix: np.ndarray, n: int = 7) -> pd.DataFrame:
    g = score_grid(matrix, n)
    return pd.DataFrame([{"home": h, "away": a, "p": float(g.loc[h, a])}
                         for h in range(n) for a in range(n)])


def _binned(dist: np.ndarray, top: int) -> pd.DataFrame:
    vals = list(dist[:top]) + [float(dist[top:].sum())]
    labels = [str(i) for i in range(top)] + [f"{top}+"]
    return pd.DataFrame({"Probability": vals}, index=pd.Index(labels, name="Goals"))


def goal_distributions(matrix: np.ndarray) -> dict[str, pd.DataFrame]:
    mk = markets(matrix[None])
    return {"total": _binned(mk.total[0], 8), "home": _binned(mk.home_goals[0], 6),
            "away": _binned(mk.away_goals[0], 6)}


def recent_counts(train: pd.DataFrame, team_ids: list[str], anchor: pd.Timestamp) -> dict:
    d = match_dates(train)
    recent = train[d >= anchor - pd.Timedelta(days=RECENT_DAYS)]
    return {t: int(((recent["home_team_id"] == t) | (recent["away_team_id"] == t)).sum())
            for t in team_ids}


def limitations(ctx: Context) -> dict:
    """Training size and thin-data flags for the selected fixture."""
    r = ctx.fixture.iloc[0]
    counts = recent_counts(ctx.train, [r["home_team_id"], r["away_team_id"]], ctx.anchor)
    names = {r["home_team_id"]: r["home"], r["away_team_id"]: r["away"]}
    thin = [{"team": names[t], "recent_matches": n} for t, n in counts.items()
            if n < MIN_RECENT_MATCHES]
    return {"n_train": int(len(ctx.train)), "thin": thin,
            "recent_counts": {names[t]: n for t, n in counts.items()}}


def actual_result(fixture: pd.DataFrame) -> str | None:
    r = fixture.iloc[0]
    if pd.isna(r["fthg"]):
        return None
    hg, ag = int(r["fthg"]), int(r["ftag"])
    outcome = "home win" if hg > ag else "draw" if hg == ag else "away win"
    return f"{r['home']} {hg}-{ag} {r['away']} ({outcome})"


# --- team history ------------------------------------------------------------------------------
def team_options(df: pd.DataFrame) -> dict[str, str]:
    """Team display name -> team id."""
    names = pd.concat([df[["home", "home_team_id"]].set_axis(["name", "id"], axis=1),
                       df[["away", "away_team_id"]].set_axis(["name", "id"], axis=1)])
    return {n: i for n, i in sorted(set(zip(names["name"], names["id"], strict=True)))
            if n is not None}


def team_matches(df: pd.DataFrame, team_id: str, cutoff: pd.Timestamp | None = None
                 ) -> pd.DataFrame:
    """One row per played match of the team (optionally only results available before cutoff)."""
    p = available_before(df, cutoff) if cutoff is not None else played(df)
    p = p[(p["home_team_id"] == team_id) | (p["away_team_id"] == team_id)]
    home = p["home_team_id"] == team_id
    out = pd.DataFrame({
        "date": pd.to_datetime(p["kickoff_date_local"]), "season": p["season"],
        "venue": np.where(home, "H", "A"),
        "opponent": np.where(home, p["away"], p["home"]),
        "gf": np.where(home, p["fthg"], p["ftag"]).astype(int),
        "ga": np.where(home, p["ftag"], p["fthg"]).astype(int),
    }, index=p.index)
    out["result"] = np.where(out["gf"] > out["ga"], "W",
                             np.where(out["gf"] == out["ga"], "D", "L"))
    return out.sort_values("date", kind="stable")


def season_summary(matches: pd.DataFrame) -> pd.DataFrame:
    cols = ["Season", "P", "W", "D", "L", "GF", "GA", "GD", "Pts"]
    if matches.empty:
        return pd.DataFrame(columns=cols)
    rows = []
    for s, g in matches.groupby("season"):
        counts = g["result"].value_counts()
        w, d, lo = (int(counts.get(k, 0)) for k in ("W", "D", "L"))
        gf, ga = int(g["gf"].sum()), int(g["ga"].sum())
        rows.append([s, len(g), int(w), int(d), int(lo), gf, ga, gf - ga, int(3 * w + d)])
    return pd.DataFrame(rows, columns=cols).sort_values("Season", ascending=False)


def last_results(matches: pd.DataFrame, n: int = 10) -> pd.DataFrame:
    t = matches.tail(n).iloc[::-1]
    return pd.DataFrame({"Date": t["date"].dt.date, "Venue": t["venue"],
                         "Opponent": t["opponent"], "Score": t["gf"].astype(str) + "-"
                         + t["ga"].astype(str), "Result": t["result"]}).reset_index(drop=True)


def rolling_goals(matches: pd.DataFrame, window: int = 10) -> pd.DataFrame:
    if matches.empty:
        return pd.DataFrame(columns=["Goals for", "Goals against"])
    m = matches.reset_index(drop=True)
    out = pd.DataFrame({"Goals for": m["gf"].rolling(window, min_periods=3).mean(),
                        "Goals against": m["ga"].rolling(window, min_periods=3).mean()})
    out.index = pd.DatetimeIndex(m["date"])
    return out.dropna()


# --- model evaluation reports -----------------------------------------------------------------
def eval_header(report: dict) -> dict:
    return {"n_fixtures": report.get("n_fixtures"), "seasons": report.get("seasons") or [],
            "label": report.get("label", "retrospective backtest"),
            "config_hash": report.get("config_hash"),
            "test_set_status": report.get("test_set_status"),
            "split": report.get("split"), "generated_at_utc": report.get("generated_at_utc"),
            "abstentions": report.get("abstentions") or {}}


def _ci(lo: float, hi: float, mean: float, digits: int = 4) -> str:
    return f"{mean:.{digits}f} [{lo:.{digits}f}, {hi:.{digits}f}]"


def metrics_table(report: dict) -> pd.DataFrame:
    """Mean and 95% CI per model and metric (lower is better for every metric shown)."""
    rows = []
    for model, res in (report.get("models") or {}).items():
        row = {"Model": model}
        for k, label in METRIC_LABELS.items():
            if k in res:
                row[label] = _ci(*res[k]["ci95"], res[k]["mean"])
        rows.append(row)
    return pd.DataFrame(rows)


def diff_table(report: dict, baseline: str = "naive") -> pd.DataFrame:
    """Paired difference vs the baseline (negative = lower loss than baseline) with its CI."""
    rows = []
    for model, res in (report.get("models") or {}).items():
        if model == baseline:
            continue
        row = {"Model": model}
        for k, label in METRIC_LABELS.items():
            d = (res.get(k) or {}).get(f"diff_vs_{baseline}")
            if d:
                lo, hi = d["ci95"]
                flag = "" if (lo > 0 or hi < 0) else " (CI includes 0)"
                row[label] = _ci(lo, hi, d["mean"]) + flag
        rows.append(row)
    return pd.DataFrame(rows)


def ci_includes_zero(report: dict, baseline: str = "naive") -> list[tuple[str, str]]:
    """(model, metric label) pairs whose difference vs baseline has a CI containing zero."""
    out = []
    for model, res in (report.get("models") or {}).items():
        for k, label in METRIC_LABELS.items():
            d = (res.get(k) or {}).get(f"diff_vs_{baseline}")
            if d and d["ci95"][0] <= 0 <= d["ci95"][1]:
                out.append((model, label))
    return out


def calibration_summary(report: dict) -> pd.DataFrame:
    rows = []
    for model, res in (report.get("models") or {}).items():
        for key, label in CALIBRATION_LABELS.items():
            c = (res.get("calibration") or {}).get(key)
            if c:
                slope, icpt = c.get("slope"), c.get("intercept")
                rows.append({"Model": model, "Market": label, "ECE": round(c["ece"], 4),
                             # None: forecasts too constant for a slope (e.g. naive)
                             "Slope": None if slope is None else round(slope, 3),
                             "Intercept": None if icpt is None else round(icpt, 3)})
    return pd.DataFrame(rows)


def by_season_frame(report: dict) -> pd.DataFrame:
    data = {m: r["by_season_logloss_1x2"] for m, r in (report.get("models") or {}).items()
            if r.get("by_season_logloss_1x2")}
    return pd.DataFrame(data).sort_index()


def base_rate_table(report: dict) -> pd.DataFrame:
    """Observed base rates vs each model's mean predicted probability."""
    obs = report.get("observed") or {}
    rows = []
    for key, label in CALIBRATION_LABELS.items():
        row = {"Market": label, "Observed": obs.get(OBSERVED_KEYS[key])}
        for model, res in (report.get("models") or {}).items():
            tab = ((res.get("calibration") or {}).get(key) or {}).get("table") or []
            n = sum(b["n"] for b in tab)
            row[model] = sum(b["n"] * b["mean_pred"] for b in tab) / n if n else None
        rows.append(row)
    goals = {"Market": "Mean total goals", "Observed": obs.get("mean_goals")}
    for model, res in (report.get("models") or {}).items():
        goals[model] = (res.get("mean_pred") or {}).get("exp_goals")
    rows.append(goals)
    return pd.DataFrame(rows)
