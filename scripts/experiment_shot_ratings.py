"""Research experiment (not a model version): shot-based totals ratings on the PL development
split only. Run it yourself after ``notadegen import-match-stats --dir <folder>``.

Method, in the spirit of Wheatcroft (2020), "A profitable model for predicting the over/under
market in football", International Journal of Forecasting 36(3):916-932 (GAP ratings):

* For each statistic (shots, shots on target, corners) every team has four ratings: home attack
  HA, home defence HD, away attack AA, away defence AD. The expected home count for i v j is
  (HA_i + AD_j)/2 and the expected away count (AA_j + HD_i)/2. After a match with home count S
  and error e = S - (HA_i + AD_j)/2:  HA_i += lam*phi*e,  AA_i += lam*(1-phi)*e,
  AD_j += lam*phi*e,  HD_j += lam*(1-phi)*e  (and symmetrically for the away count), floored at
  0. This is an exponentially weighted rating. New teams start at the running league mean.
  ``lam`` and ``phi`` are fixed a priori (defaults 0.1 and 0.75), not tuned.
* The expected match totals of the three statistics are mapped to expected total goals with a
  Poisson GLM (log link, log features). The GLM is refitted at every forecast anchor on matches
  whose result and statistics were available before the anchor (RETRO_V1), using only feature
  values computed before each of those matches. Total goals ~ Poisson(mu).

Forecasts are made 24h before kick-off on the daily anchor grid of the main walk-forward. They
are scored on the development split (``protocol.SPLITS["dev"]``) against the naive league base
rate (empirical total-goals distribution of the last three years) and, when
``data/reports/v2_dev_rates_dixon_coles.csv`` exists (``notadegen tune-v2``), the v2.1
Dixon-Coles totals. Reported: total-goals log loss (0..6, 7+), over 2.5 log loss and Brier,
over 2.5 calibration (slope) and ISO-week block-bootstrap 95% intervals, including paired
differences against the base rate.

Validation and test seasons are never loaded unless you pass ``--split`` with
``--i-understand-this-is-not-dev``; do not do that while models are still being chosen.

Usage: uv run python scripts/experiment_shot_ratings.py [--data-dir data]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import poisson

from notadegen.availability import RETRO_V1, assert_available
from notadegen.evaluation.metrics import EPS, _blocks, bootstrap, calibration
from notadegen.evaluation.protocol import SPLITS
from notadegen.evaluation.walkforward import TOTAL_BINS, add_forecast_times
from notadegen.matches import played
from notadegen.models.base import match_dates

STATS = ("shots", "shots_on_target", "corners")
BASELINE = "naive_base_rate"


def check_split(split: str, *, allow: bool) -> list[str]:
    if split not in SPLITS:
        raise ValueError(f"unknown split {split}")
    if split != "dev" and not allow:
        raise ValueError(f"refusing to score the {split} split: this experiment is for the "
                         "development split (pass --i-understand-this-is-not-dev to override)")
    return SPLITS[split]


# --- GAP-style ratings ---------------------------------------------------------------------------
class GapRatings:
    def __init__(self, lam: float = 0.1, phi: float = 0.75):
        self.lam, self.phi = lam, phi
        self.r: dict[str, dict[str, list[float]]] = {s: {} for s in STATS}  # [HA, HD, AA, AD]
        self.n: dict[str, int] = {}
        self.mean = {s: None for s in STATS}  # running league mean per team-match
        self.seen = {s: 0 for s in STATS}

    def _get(self, s: str, team: str) -> list[float]:
        if team not in self.r[s]:
            m = self.mean[s] if self.mean[s] is not None else 0.0
            self.r[s][team] = [m, m, m, m]
        return self.r[s][team]

    def update(self, home: str, away: str, row: dict) -> None:
        for s in STATS:
            sh, sa = row.get(f"home_{s}"), row.get(f"away_{s}")
            if sh is None or sa is None or pd.isna(sh) or pd.isna(sa):
                continue
            self.seen[s] += 1
            m = 0.5 * (sh + sa)
            self.mean[s] = m if self.mean[s] is None else self.mean[s] + 0.02 * (m - self.mean[s])
            hi, aj = self._get(s, home), self._get(s, away)
            HA, HD, AA, AD = 0, 1, 2, 3
            lam, phi = self.lam, self.phi
            e = sh - (hi[HA] + aj[AD]) / 2
            f = sa - (aj[AA] + hi[HD]) / 2
            hi[HA] = max(hi[HA] + lam * phi * e, 0)
            hi[AA] = max(hi[AA] + lam * (1 - phi) * e, 0)
            aj[AD] = max(aj[AD] + lam * phi * e, 0)
            aj[HD] = max(aj[HD] + lam * (1 - phi) * e, 0)
            aj[AA] = max(aj[AA] + lam * phi * f, 0)
            aj[HA] = max(aj[HA] + lam * (1 - phi) * f, 0)
            hi[HD] = max(hi[HD] + lam * phi * f, 0)
            hi[AD] = max(hi[AD] + lam * (1 - phi) * f, 0)
        for t in (home, away):
            self.n[t] = self.n.get(t, 0) + 1

    def features(self, home: str, away: str, min_matches: int) -> dict | None:
        if min(self.n.get(home, 0), self.n.get(away, 0)) < min_matches:
            return None
        out = {}
        for s in STATS:
            if home not in self.r[s] or away not in self.r[s]:
                return None
            hi, aj = self.r[s][home], self.r[s][away]
            out[f"exp_total_{s}"] = (hi[0] + aj[3]) / 2 + (aj[2] + hi[1]) / 2
        return out


# --- Poisson GLM ---------------------------------------------------------------------------------
def design(feat: pd.DataFrame) -> np.ndarray:
    cols = [np.log(np.clip(feat[f"exp_total_{s}"].to_numpy(float), 0.1, None)) for s in STATS]
    return np.column_stack([np.ones(len(feat)), *cols])


def fit_poisson_glm(X: np.ndarray, y: np.ndarray, ridge: float = 1e-3) -> np.ndarray:
    beta = np.zeros(X.shape[1])
    beta[0] = np.log(max(y.mean(), 0.1))
    pen = ridge * np.eye(X.shape[1])
    pen[0, 0] = 0.0
    for _ in range(100):
        mu = np.exp(np.clip(X @ beta, -10, 5))
        g = X.T @ (y - mu) - pen @ beta
        H = X.T @ (X * mu[:, None]) + pen + 1e-9 * np.eye(X.shape[1])
        step = np.linalg.solve(H, g)
        beta = beta + step
        if np.abs(step).max() < 1e-9:
            break
    return beta


def total_dist_poisson(mu: np.ndarray) -> np.ndarray:
    k = np.arange(TOTAL_BINS - 1)
    p = poisson.pmf(k[None, :], mu[:, None])
    return np.column_stack([p, np.clip(1 - p.sum(axis=1), 0, 1)])


def total_dist_from_matrix(m: np.ndarray) -> np.ndarray:
    g = m.shape[1]
    tot = np.add.outer(np.arange(g), np.arange(g))
    out = np.stack([(m * (tot == k)).sum((1, 2)) for k in range(TOTAL_BINS - 1)], 1)
    return np.column_stack([out, np.clip(1 - out.sum(axis=1), 0, 1)])


# --- optional v2.1 Dixon-Coles totals from saved dev rates ---------------------------------------
def dc_v21_totals(path: Path) -> pd.DataFrame | None:
    if not path.exists():
        return None
    from notadegen.models.base import normalize, poisson_matrix
    from notadegen.models.goals import safe_rho
    from notadegen.models.totals import shrink_rates
    df = pd.read_csv(path)
    lh, la = shrink_rates(df["lam_h"].to_numpy(), df["lam_a"].to_numpy(),
                          df["m_730"].to_numpy(), 0.5)  # frozen v2.1 dixon_coles shrinkage
    m = poisson_matrix(lh, la).copy()
    r = safe_rho(df["rho"].to_numpy(float), lh, la)
    m[:, 0, 0] *= 1 - lh * la * r
    m[:, 0, 1] *= 1 + lh * r
    m[:, 1, 0] *= 1 + la * r
    m[:, 1, 1] *= 1 - r
    dist = total_dist_from_matrix(normalize(m))
    out = pd.DataFrame(dist, columns=[f"p_total_{k}" for k in range(TOTAL_BINS)])
    out.insert(0, "fixture_id", df["fixture_id"].to_numpy())
    return out


# --- walk-forward --------------------------------------------------------------------------------
def run_experiment(frame: pd.DataFrame, stats: pd.DataFrame, eval_seasons: list[str], *,
                   lam: float = 0.1, phi: float = 0.75, min_matches: int = 3,
                   min_train: int = 500, glm_window_days: int = 5 * 365,
                   base_window_days: int = 3 * 365, horizon: timedelta = timedelta(hours=24),
                   dc_totals: pd.DataFrame | None = None, n_boot: int = 1000) -> dict:
    """``frame``: canonical match frame (matches.match_frame). ``stats``: one row per fixture
    with fixture_id, usable_from_utc and home_/away_ shots, shots_on_target, corners."""
    last = max(eval_seasons)
    frame = played(frame[frame["season"] <= last])  # nothing after the evaluated seasons
    cols = ["fixture_id", "usable_from_utc", *[f"{side}_{s}" for s in STATS
                                                for side in ("home", "away")]]
    st = stats.dropna(subset=["fixture_id"]).drop_duplicates("fixture_id")[cols]
    m = frame.merge(st, on="fixture_id", how="left")
    m["stats_usable_utc"] = pd.to_datetime(m["usable_from_utc"], utc=True)
    m["stats_usable_utc"] = m[["stats_usable_utc", "result_available_utc"]].max(axis=1)
    m = add_forecast_times(m, horizon)
    m["_date"] = match_dates(m)
    events = m.dropna(subset=["usable_from_utc"]).sort_values("stats_usable_utc")
    ev_rows = events.to_dict("records")
    ev_times = events["stats_usable_utc"].tolist()
    gap = GapRatings(lam, phi)
    feats: dict[str, dict] = {}
    preds = []
    total = (m["fthg"] + m["ftag"]).to_numpy(int)
    m["_total"] = total
    ptr = 0
    last_coef = None
    for anchor in sorted(m["anchor_utc"].unique()):
        a = pd.Timestamp(anchor)
        while ptr < len(ev_rows) and ev_times[ptr] < a:
            r = ev_rows[ptr]
            gap.update(r["home_team_id"], r["away_team_id"], r)
            ptr += 1
        tgt = m[m["anchor_utc"] == anchor]
        for r in tgt.itertuples(index=False):
            f = gap.features(r.home_team_id, r.away_team_id, min_matches)
            if f is not None:
                feats[r.fixture_id] = f
        tgt = tgt[tgt["season"].isin(eval_seasons)]
        if tgt.empty:
            continue
        hist = m[(m["result_available_utc"] < a)
                 & (m["_date"] >= a - pd.Timedelta(days=base_window_days))]
        assert_available(hist["result_available_utc"], a)
        counts = np.bincount(np.minimum(hist["_total"].to_numpy(int), TOTAL_BINS - 1),
                             minlength=TOTAL_BINS) + 0.5
        base = counts / counts.sum()
        train = m[(m["stats_usable_utc"] < a) & m["fixture_id"].isin(list(feats))
                  & (m["_date"] >= a - pd.Timedelta(days=glm_window_days))]
        assert_available(train["stats_usable_utc"], a, what="GLM training rows")
        coef = None
        if len(train) >= min_train:
            F = pd.DataFrame([feats[f] for f in train["fixture_id"]])
            coef = fit_poisson_glm(design(F), train["_total"].to_numpy(float))
            last_coef = {"intercept_and_log_features": coef.round(4).tolist(),
                         "features": [f"log exp_total_{s}" for s in STATS],
                         "n_train": len(train), "anchor": a.isoformat()}
        for r in tgt.itertuples(index=False):
            preds.append({"model": BASELINE, "fixture_id": r.fixture_id,
                          **{f"p_total_{k}": base[k] for k in range(TOTAL_BINS)}})
            if coef is not None and r.fixture_id in feats:
                mu = float(np.exp(design(pd.DataFrame([feats[r.fixture_id]])) @ coef)[0])
                d = total_dist_poisson(np.array([mu]))[0]
                preds.append({"model": "shot_rating_glm", "fixture_id": r.fixture_id,
                              "exp_total": mu,
                              **{f"p_total_{k}": d[k] for k in range(TOTAL_BINS)}})
    p = pd.DataFrame(preds)
    if p.empty:
        raise ValueError(f"no forecasts for {eval_seasons}")
    if dc_totals is not None:
        dc = dc_totals[dc_totals["fixture_id"].isin(p["fixture_id"])].assign(
            model="dixon_coles_v2_1")
        p = pd.concat([p, dc], ignore_index=True)
    out = score(p, m, n_boot=n_boot)
    out.update({"eval_seasons": sorted(eval_seasons), "policy": RETRO_V1.name,
                "horizon_hours": horizon.total_seconds() / 3600,
                "params": {"lam": lam, "phi": phi, "min_matches": min_matches,
                           "min_train": min_train, "glm_window_days": glm_window_days,
                           "base_window_days": base_window_days},
                "stats_coverage_of_targets": float(
                    m[m["season"].isin(eval_seasons)]["usable_from_utc"].notna().mean()),
                "glm_coefficients_last": last_coef})
    return out


def score(p: pd.DataFrame, m: pd.DataFrame, *, n_boot: int) -> dict:
    models = sorted(p["model"].unique())
    common = set.intersection(*(set(p.loc[p["model"] == k, "fixture_id"]) for k in models))
    meta = m[m["fixture_id"].isin(common)].sort_values("fixture_id")
    blocks = _blocks(meta["_date"])
    y = np.minimum(meta["_total"].to_numpy(int), TOTAL_BINS - 1)
    over = (meta["_total"].to_numpy() > 2.5).astype(float)
    idx = np.arange(len(meta))
    losses, res = {}, {}
    for k in models:
        q = p[(p["model"] == k) & p["fixture_id"].isin(common)].sort_values("fixture_id")
        dist = q[[f"p_total_{j}" for j in range(TOTAL_BINS)]].to_numpy()
        po = np.clip(dist[:, 3:].sum(axis=1), EPS, 1 - EPS)
        losses[k] = {
            "logloss_total": -np.log(np.clip(dist[idx, y], EPS, 1)),
            "logloss_over_2_5": -(over * np.log(po) + (1 - over) * np.log(1 - po)),
            "brier_over_2_5": (po - over) ** 2}
        cal = calibration(po, over)
        res[k] = {"calibration_over_2_5": {kk: cal[kk] for kk in ("ece", "intercept", "slope")},
                  "mean_p_over_2_5": float(po.mean())}
        if "exp_total" in q and q["exp_total"].notna().all():
            res[k]["mean_exp_total"] = float(q["exp_total"].mean())
    for k in models:
        for metric, v in losses[k].items():
            lo, hi = bootstrap(v, blocks, n_boot=n_boot)
            res[k][metric] = {"mean": float(v.mean()), "ci95": [lo, hi]}
            if k != BASELINE and BASELINE in losses:
                d = v - losses[BASELINE][metric]
                dlo, dhi = bootstrap(d, blocks, n_boot=n_boot)
                res[k][metric][f"diff_vs_{BASELINE}"] = {"mean": float(d.mean()),
                                                         "ci95": [dlo, dhi]}
    return {"n_fixtures": len(common),
            "observed": {"mean_total": float(meta["_total"].mean()),
                         "over_2_5": float(over.mean())},
            "models": res}


def main() -> int:
    ap = argparse.ArgumentParser(description="shot-based totals ratings, development split")
    ap.add_argument("--data-dir", default=os.environ.get("NOTADEGEN_DATA_DIR") or "data")
    ap.add_argument("--split", default="dev", choices=sorted(SPLITS))
    ap.add_argument("--i-understand-this-is-not-dev", action="store_true")
    ap.add_argument("--lam", type=float, default=0.1)
    ap.add_argument("--phi", type=float, default=0.75)
    ap.add_argument("--n-boot", type=int, default=1000)
    a = ap.parse_args()
    try:
        seasons = check_split(a.split, allow=a.i_understand_this_is_not_dev)
    except ValueError as exc:
        print(exc)
        return 2
    from notadegen import match_stats as ms
    from notadegen.matches import match_frame
    from notadegen.store import DB_NAME, read_tables
    data = Path(a.data_dir)
    if not (data / DB_NAME).exists():
        print(f"no database at {data / DB_NAME}; run `notadegen ingest` first")
        return 2
    stats = ms.load(data)
    stats = stats[(stats["div"] == ms.PL_DIV) & stats["fixture_id"].notna()]
    if stats.empty:
        print("no imported match statistics matched to PL fixtures; run "
              "`notadegen import-match-stats --dir <folder>` first (docs/match_stats.md)")
        return 1
    frame = match_frame(read_tables(data / DB_NAME), RETRO_V1)
    dc = dc_v21_totals(data / "reports" / "v2_dev_rates_dixon_coles.csv")
    if dc is not None and a.split != "dev":
        dc = None  # the saved rates cover the development split only
    out = run_experiment(frame, stats, seasons, lam=a.lam, phi=a.phi, dc_totals=dc,
                         n_boot=a.n_boot)
    out["run_at_utc"] = datetime.now(UTC).isoformat(timespec="seconds")
    out["note"] = ("Research experiment on football-data.co.uk statistics downloaded by hand; "
                   "not a model version and not a betting signal.")
    path = data / "reports" / f"experiment_shot_ratings_{a.split}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print(f"{out['n_fixtures']} fixtures, seasons {seasons[0]}..{seasons[-1]}")
    for k, r in out["models"].items():
        print(f"{k:22} total LL {r['logloss_total']['mean']:.4f} "
              f"O2.5 LL {r['logloss_over_2_5']['mean']:.4f} "
              f"Brier {r['brier_over_2_5']['mean']:.4f} "
              f"slope {r['calibration_over_2_5']['slope']}")
    print(f"report -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
