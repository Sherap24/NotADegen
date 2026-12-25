"""Research experiment: do ratings from many leagues, in one small boosted-tree model, help the PL?

Idea: Berrar, Lopes & Dubitzky (2019), Machine Learning 108, 97-126 (rating features pooled over
leagues, k-NN and XGBoost, Soccer Prediction Challenge). This is not a reproduction of that paper.

PROTOCOL, written and committed before any model score was computed
------------------------------------------------------------------
Data. Premier League 2000/01 on from DuckDB. Bundesliga (from 2010/11), La Liga (2012/13), Serie A
(2013/14), Ligue 1 (2014/15), Portugal and Netherlands (2018/19) from data/cl/domestic_matches.csv
(sha256 checked). The CSV's PL rows are only used to check team ids and scores, because 66 of them
(the 2019/20 restart) are dated one year too early, which would leak results. Seasons after
2022/23 (after 2024/25 with --check-validation) are dropped at load in every league, so 2025/26 and
2026/27 are never used.

Anchor. As in the repo's walk-forward: 00:00 UTC on the day of kickoff minus 24 hours, so never
later than T-24h. A result counts only if result_available_utc < anchor. Same rule in all leagues.

Features (12), all read at the match's own anchor, no club or league name:
  elo_diff             home minus away Elo in the match's own league (K 15, home edge 50, 20% summer
                       regression to last season's clubs, promoted clubs at the three weakest)
  log_home, log_away   expected log goals from attack/defence ratings that move by 0.013 times the
                       goal miss (ScoreDrivenConfig class defaults)
  league_home, league_away, league_draw   means over the league's last 380 results
  form_home, form_away                    mean goal difference, last 9 league matches (0 if none)
  rest_home, rest_away                    days since the last known league match, capped at 14
  played_home, played_away                league matches played this season
None of these settings is tuned here. K, home edge and the 0.013 steps come from earlier work on PL
development seasons, so they are slightly favourable to every model, comparators included.

Training. Each league's first covered season only warms ratings up. For each scored season one fit
is made, as of the first PL anchor of that season, on all rows with result_available_utc < as_of.
Features still update at every anchor.

Candidates:
  1 trees_multi   HistGradientBoostingClassifier (scikit-learn 1.7.2), rows of all seven leagues
  2 trees_pl      the same with PL rows only (same features, same grid)
  3 logit_multi   multinomial logistic regression on standardised features, rows as in 1
  4 trees_multi+dc   equal-weight average of 1 and Dixon-Coles v1 (descriptive only)
Grid for trees (6): max_leaf_nodes {4, 8} x max_iter {60, 120, 240}; fixed learning rate 0.05,
min_samples_leaf 100, l2 10, no early stopping. Grid for logit (3): C {0.001, 0.01, 0.1}.
For scored season S each model takes the setting with the lowest mean PL log loss over the three
seasons before S, each forecast by a season-forward fit as above.

Comparators, daily refits, identical fixtures: Dixon-Coles v1, Elo v1, and the frozen v4 average.
All three have settings chosen on data that include these seasons, which favours them slightly.

Scored seasons: 2015/16-2022/23 (8 seasons, 3,040 matches; every selection season
from 2012/13 on has another league in training). Primary score: 1X2 natural log loss. Then RPS and
Brier. Paired differences with 95% week-block bootstrap intervals, 2,000 resamples. "What other
leagues add" is trees_multi minus trees_pl.

Validation rule. The one candidate is trees_multi. 2023/24-2024/25 is scored once, only if on the
development seasons (a) the interval of trees_multi minus Dixon-Coles v1 lies wholly below zero and
(b) its mean log loss is below those of trees_pl and the v4 average. Its setting is then the one
chosen on 2020/21-2022/23, fixed for both seasons. Otherwise validation is not read.
No result here changes a live model.

Usage (scikit-learn is not a project dependency):
  OMP_NUM_THREADS=1 uv run --no-sync --with scikit-learn==1.7.2 python \
      scripts/experiment_cross_league.py --data-dir data [--check-validation]
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict, deque
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from notadegen.availability import RETRO_V1
from notadegen.cl.global_elo import read_domestic_csv
from notadegen.cli import load_tables
from notadegen.evaluation.metrics import _blocks, bootstrap, outcome_index
from notadegen.evaluation.protocol import ROOT, SPLITS, code_fingerprint, load_config
from notadegen.evaluation.walkforward import add_forecast_times, walk_forward
from notadegen.matches import match_frame, played
from notadegen.models.elo import _gd_mult
from notadegen.models.score_driven import START_LEVEL, ScoreDrivenConfig
from notadegen.snapshots import LookaheadError

DOMESTIC_SHA256 = "92273e42bddc437eb2f442d9da219e0d29cfb67cc1e71816ff2e26da752dca33"
PL = "en.1"
SCORED = [s for s in SPLITS["dev"] if s >= "2015/16"]
N_INNER = 3
FEATURES = ["elo_diff", "log_home", "log_away", "league_home", "league_away", "league_draw",
            "form_home", "form_away", "rest_home", "rest_away", "played_home", "played_away"]
ELO_K, ELO_HOME, ELO_REGRESSION = 15.0, 50.0, 0.2
RATES = ScoreDrivenConfig()
FORM, LEAGUE_WINDOW, REST_CAP = 9, 380, 14.0
TREE_GRID = [(leaves, iters) for leaves in (4, 8) for iters in (60, 120, 240)]
LOGIT_GRID = [0.001, 0.01, 0.1]
V4 = ROOT / "config" / "models_v4_average_candidate.json"
P = ["p_home", "p_draw", "p_away"]


# --- data -----------------------------------------------------------------------------------

def load(data_dir: Path, last_season: str) -> pd.DataFrame:
    """Played matches of all leagues up to ``last_season``; PL from DuckDB, the rest from CSV."""
    path = data_dir / "cl" / "domestic_matches.csv"
    if hashlib.sha256(path.read_bytes()).hexdigest() != DOMESTIC_SHA256:
        raise SystemExit(f"{path} is not the pinned file")
    pl = match_frame(load_tables(argparse.Namespace(data_dir=str(data_dir))), RETRO_V1)
    pl = played(pl[pl["season"] <= last_season]).assign(league=PL)
    dom = read_domestic_csv(path)
    dom = played(dom[dom["season"] <= last_season])
    check_same_league(pl, dom[dom["league"] == PL])
    other = dom[dom["league"] != PL]
    if set(other["home_team_id"]) & set(pl["home_team_id"]):
        raise SystemExit("a club id appears in two leagues")
    cols = ["league", "fixture_id", "season", "kickoff_utc", "kickoff_date_local", "kickoff_tz",
            "home_team_id", "away_team_id", "home", "away", "status", "fthg", "ftag",
            "result_available_utc"]
    df = pd.concat([pl[cols], other[cols]], ignore_index=True)
    df["kickoff_date_local"] = pd.to_datetime(df["kickoff_date_local"]).dt.date
    start = pd.to_datetime(df["season"].str[:4] + "-08-01", utc=True)
    if (df["kickoff_utc"].isna() | (df["kickoff_utc"] < start)).any():
        raise SystemExit("a match has no kickoff or is dated before its season")
    return df


def check_same_league(pl: pd.DataFrame, dom: pd.DataFrame) -> None:
    key = ["season", "home_team_id", "away_team_id"]
    pl = pl[pl["season"] >= dom["season"].min()]
    both = pl.merge(dom, on=key, how="outer", suffixes=("", "_csv"), indicator=True)
    same = (both["fthg"] == both["fthg_csv"]) & (both["ftag"] == both["ftag_csv"])
    if not ((both["_merge"] == "both") & same).all():
        raise SystemExit("PL team ids or scores differ between DuckDB and the CSV")


# --- features -------------------------------------------------------------------------------

class LeagueState:
    """Ratings and running rates of one league. ``add`` takes one result, ``read`` changes
    nothing except starting a new season, which uses only results already added."""

    def __init__(self):
        self.season: str | None = None
        self.elo: dict[str, float] = {}
        self.attack: dict[str, float] = {}
        self.defence: dict[str, float] = {}
        self.new = (1500.0, START_LEVEL, 0.0)  # Elo, attack, defence of a club new to the league
        self.home = RATES.home_start
        self.n_played: dict[str, int] = defaultdict(int)
        self.form: dict[str, deque] = defaultdict(lambda: deque(maxlen=FORM))
        self.last: dict[str, pd.Timestamp] = {}
        self.recent: deque = deque(maxlen=LEAGUE_WINDOW)

    def start(self, season: str) -> None:
        if season == self.season:
            return
        if self.season is not None and season < self.season:
            raise LookaheadError(f"{season} result or fixture after {self.season} started")
        clubs = sorted(self.n_played)
        if clubs:  # only last season's clubs carry over
            kept = []
            for rating, share in ((self.elo, 1 - ELO_REGRESSION), (self.attack, RATES.carryover),
                                  (self.defence, RATES.carryover)):
                mean = float(np.mean([rating[t] for t in clubs]))
                kept.append({t: mean + share * (rating[t] - mean) for t in clubs})
            self.elo, self.attack, self.defence = kept
            low = sorted(clubs, key=lambda t: self.attack[t] + self.defence[t])[:3]
            self.new = (float(np.mean(sorted(self.elo.values())[:3])),
                        float(np.mean([self.attack[t] for t in low])),
                        float(np.mean([self.defence[t] for t in low])))
        self.season, self.n_played = season, defaultdict(int)

    def _ratings(self, t: str) -> tuple[float, float, float]:
        if t not in self.elo:
            return self.new
        return self.elo[t], self.attack[t], self.defence[t]

    def read(self, season: str, h: str, a: str, kickoff: pd.Timestamp) -> list[float]:
        self.start(season)
        (eh, ah, dh), (ea, aa, da) = self._ratings(h), self._ratings(a)
        league = np.mean(self.recent, axis=0) if self.recent else (np.nan,) * 3
        form = [float(np.mean(self.form[t])) if self.form.get(t) else 0.0 for t in (h, a)]
        rest = [min((kickoff - self.last[t]).total_seconds() / 86400, REST_CAP)
                if t in self.last else REST_CAP for t in (h, a)]
        return [eh - ea, self.home + ah - da, aa - dh, *league, *form, *rest,
                self.n_played.get(h, 0), self.n_played.get(a, 0)]

    def add(self, season: str, h: str, a: str, x: float, y: float, kickoff: pd.Timestamp) -> None:
        self.start(season)
        for t in (h, a):
            self.elo[t], self.attack[t], self.defence[t] = self._ratings(t)
        expected = 1 / (1 + 10 ** (-(self.elo[h] + ELO_HOME - self.elo[a]) / 400))
        move = ELO_K * _gd_mult(int(x - y)) * ((x > y) + 0.5 * (x == y) - expected)
        self.elo[h] += move
        self.elo[a] -= move
        miss_h = x - np.exp(self.home + self.attack[h] - self.defence[a])
        miss_a = y - np.exp(self.attack[a] - self.defence[h])
        self.attack[h] += RATES.attack_step * miss_h
        self.defence[a] -= RATES.defence_step * miss_h
        self.attack[a] += RATES.attack_step * miss_a
        self.defence[h] -= RATES.defence_step * miss_a
        self.home += RATES.home_step * (miss_h - miss_a) / 2
        for t, gd in ((h, x - y), (a, y - x)):
            self.form[t].append(gd)
            self.n_played[t] += 1
            self.last[t] = max(kickoff, self.last.get(t, kickoff))
        self.recent.append((x, y, float(x == y)))


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    """``df`` plus ``anchor_utc``, FEATURES, the outcome ``y`` and a ``warmup`` flag."""
    df = add_forecast_times(df, timedelta(hours=24)).reset_index(drop=True)
    out = np.full((len(df), len(FEATURES)), np.nan)
    for _, g in df.groupby("league"):
        cols = [g[c].tolist() for c in ("season", "home_team_id", "away_team_id", "fthg", "ftag",
                                        "kickoff_utc", "result_available_utc", "anchor_utc")]
        season, home, away, x, y, kick, avail, anchor = cols
        pos = g.index.to_numpy()
        fid = g["fixture_id"].tolist()
        by_result = sorted(range(len(g)), key=lambda i: (avail[i], kick[i], fid[i]))
        state, j = LeagueState(), 0
        for i in sorted(range(len(g)), key=lambda i: (anchor[i], fid[i])):
            while j < len(g) and avail[by_result[j]] < anchor[i]:
                k = by_result[j]
                state.add(season[k], home[k], away[k], x[k], y[k], kick[k])
                j += 1
            out[pos[i]] = state.read(season[i], home[i], away[i], kick[i])
    df[FEATURES] = out
    df["y"] = outcome_index(df["fthg"].to_numpy(), df["ftag"].to_numpy())
    df["warmup"] = df["season"] == df.groupby("league")["season"].transform("min")
    return df


def split_season(feats: pd.DataFrame, season: str, *, pl_only: bool
                 ) -> tuple[pd.DataFrame, pd.DataFrame, pd.Timestamp]:
    """Training rows, PL target rows and the fit time for one season."""
    target = feats[(feats["league"] == PL) & (feats["season"] == season)]
    as_of = target["anchor_utc"].min()
    train = feats[(feats["result_available_utc"] < as_of) & ~feats["warmup"]]
    if pl_only:
        train = train[train["league"] == PL]
    if train["fixture_id"].isin(target["fixture_id"]).any():
        raise LookaheadError("a target is in its own training set")
    return train, target, as_of


# --- models ---------------------------------------------------------------------------------

def tree_forecasts(train: pd.DataFrame, target: pd.DataFrame) -> dict[tuple, np.ndarray]:
    from sklearn.ensemble import HistGradientBoostingClassifier

    out = {}
    for leaves in sorted({g[0] for g in TREE_GRID}):
        iters = {g[1] for g in TREE_GRID if g[0] == leaves}
        m = HistGradientBoostingClassifier(
            learning_rate=0.05, max_iter=max(iters), max_leaf_nodes=leaves, min_samples_leaf=100,
            l2_regularization=10.0, early_stopping=False, random_state=0)
        m.fit(train[FEATURES].to_numpy(), train["y"].to_numpy())
        # Stage n of a boosted model is the model with max_iter = n.
        for n, p in enumerate(m.staged_predict_proba(target[FEATURES].to_numpy()), start=1):
            if n in iters:
                out[(leaves, n)] = p
    return out


def logit_forecasts(train: pd.DataFrame, target: pd.DataFrame) -> dict[float, np.ndarray]:
    from sklearn.linear_model import LogisticRegression

    a, b = train[FEATURES].to_numpy(), target[FEATURES].to_numpy()
    mean, sd = a.mean(axis=0), a.std(axis=0)
    a, b = (a - mean) / sd, (b - mean) / sd
    return {c: LogisticRegression(C=c, max_iter=1000).fit(a, train["y"].to_numpy())
            .predict_proba(b) for c in LOGIT_GRID}


CANDIDATES = {"trees_multi": (tree_forecasts, False), "trees_pl": (tree_forecasts, True),
              "logit_multi": (logit_forecasts, False)}


def grid_forecasts(feats: pd.DataFrame, name: str, seasons: list[str]) -> dict[str, dict]:
    fn, pl_only = CANDIDATES[name]
    return {s: fn(*split_season(feats, s, pl_only=pl_only)[:2]) for s in seasons}


def choose(feats: pd.DataFrame, grid: dict[str, dict], before: str):
    """The setting with the lowest mean PL log loss over the N_INNER seasons before ``before``."""
    inner = [s for s in sorted(grid) if s < before][-N_INNER:]
    if len(inner) != N_INNER:
        raise ValueError(f"not enough seasons before {before}")
    y = {s: feats.loc[(feats["league"] == PL) & (feats["season"] == s), "y"].to_numpy()
         for s in inner}
    score = {c: np.mean(np.concatenate([losses(grid[s][c], y[s])["log loss"] for s in inner]))
             for c in grid[inner[0]]}
    return min(score, key=score.get)


def comparator_season(job: tuple[pd.DataFrame, str]) -> pd.DataFrame:
    df, season = job
    base = [c for c in load_config()["models"] if c["model"] in ("dixon_coles", "elo")]
    members = load_config(V4)["models"][0]["members"]
    if members[:2] != base:
        raise SystemExit("the v4 average no longer contains the frozen v1 models")
    return walk_forward(df, members, [season])


def comparators(pl: pd.DataFrame, seasons: list[str], cache: Path) -> dict[str, pd.DataFrame]:
    key = hashlib.sha256(pd.util.hash_pandas_object(pl, index=False).to_numpy().tobytes()
                         + (code_fingerprint() + V4.read_text() + str(seasons)).encode())
    path = cache / f"comparators_{key.hexdigest()[:16]}.parquet"
    if not path.exists():
        with ProcessPoolExecutor(2) as pool:
            pred = pd.concat(pool.map(comparator_season, [(pl, s) for s in seasons]))
        cache.mkdir(parents=True, exist_ok=True)
        pred[["model", "fixture_id", "abstained", *P]].to_parquet(path)
    pred = pd.read_parquet(path)
    if pred["abstained"].any():
        raise SystemExit("a model abstained; the comparison would not be paired")
    return {m: g.set_index("fixture_id")[P] for m, g in pred.groupby("model")}


# --- scoring --------------------------------------------------------------------------------

def losses(p: np.ndarray, y: np.ndarray) -> dict[str, np.ndarray]:
    hit = np.eye(3)[y]
    gap = np.cumsum(p - hit, axis=1)[:, :2]
    return {"log loss": -np.log(p[np.arange(len(p)), y]), "RPS": 0.5 * (gap ** 2).sum(axis=1),
            "Brier": ((p - hit) ** 2).sum(axis=1)}


def forecasts(feats: pd.DataFrame, pl: pd.DataFrame, seasons: list[str], names: list[str],
              cache: Path, fixed_before: str | None = None) -> tuple[pd.DataFrame, dict]:
    """PL targets in feature order and each model's probabilities for them. ``fixed_before``
    chooses one setting from the seasons before it instead of choosing again every season."""
    meta = pd.concat([split_season(feats, s, pl_only=True)[1] for s in seasons])
    comp = {m: g.loc[meta["fixture_id"]].to_numpy()
            for m, g in comparators(pl, seasons, cache).items()}
    probs = {"dixon_coles v1": comp["dixon_coles"], "elo v1": comp["elo"],
             "average v4": sum(comp.values()) / 3}
    order = SPLITS["dev"] + SPLITS["validation"]
    first = order.index(fixed_before or seasons[0]) - N_INNER
    need = order[first:order.index(seasons[-1]) + 1]
    for name in names:
        grid = grid_forecasts(feats, name, need)
        picks = {s: choose(feats, grid, fixed_before or s) for s in seasons}
        print(f"  settings {name}: {picks}")
        probs[name] = np.concatenate([grid[s][picks[s]] for s in seasons])
    probs["trees_multi+dc"] = (probs["trees_multi"] + probs["dixon_coles v1"]) / 2
    return meta, probs


def report(meta: pd.DataFrame, probs: dict[str, np.ndarray]) -> dict:
    loss = {m: losses(p, meta["y"].to_numpy()) for m, p in probs.items()}
    blocks = _blocks(meta["kickoff_utc"])

    def diff(a: str, b: str, k: str) -> tuple[float, float, float]:
        d = loss[a][k] - loss[b][k]
        return (float(d.mean()), *bootstrap(d, blocks, n_boot=2000))

    base = ["dixon_coles v1", "elo v1", "average v4"]
    pairs = [(m, b) for m in probs for b in base if m != b and m not in base]
    if "trees_pl" in probs:
        pairs += [("trees_multi", "trees_pl"), ("trees_multi", "logit_multi")]
    pairs.append(("average v4", "dixon_coles v1"))
    print(f"{len(meta)} matches, {len(np.unique(blocks))} week blocks")
    for m in probs:
        print(f"  {m:16s}" + "  ".join(f"{k} {v.mean():.4f}" for k, v in loss[m].items()))
    for a, b in pairs:
        print(f"  {a} minus {b}: " + "; ".join(
            "{} {:+.4f} [{:+.4f}, {:+.4f}]".format(k, *diff(a, b, k)) for k in loss[a]))
    by = pd.DataFrame({m: v["log loss"] for m, v in loss.items()},
                      index=meta["season"].to_numpy()).groupby(level=0).mean()
    print("log loss by season")
    print(by.round(4).to_string())
    return {"mean": {m: float(v["log loss"].mean()) for m, v in loss.items()},
            "primary": diff("trees_multi", "dixon_coles v1", "log loss")}


def rule_met(res: dict) -> bool:
    m = res["mean"]
    return res["primary"][2] < 0 and m["trees_multi"] < min(m["trees_pl"], m["average v4"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--cache-dir", default="/tmp/cross_league")
    ap.add_argument("--check-validation", action="store_true")
    args = ap.parse_args()
    cache = Path(args.cache_dir)
    saved = cache / "dev_result.json"
    if args.check_validation and not (saved.exists() and rule_met(json.loads(saved.read_text()))):
        raise SystemExit("the predeclared development rule is not met: validation is not read")
    seasons = SPLITS["validation"] if args.check_validation else SCORED
    df = load(Path(args.data_dir), max(seasons))
    feats = build_features(df)
    pl = df[df["league"] == PL].drop(columns="league").reset_index(drop=True)
    print(f"rows by league {df.groupby('league').size().to_dict()}")
    for s in seasons:
        n = [len(split_season(feats, s, pl_only=o)[0]) for o in (True, False)]
        print(f"  {s}: training rows PL {n[0]}, all leagues {n[1]}")
    if args.check_validation:
        report(*forecasts(feats, pl, seasons, ["trees_multi"], cache, fixed_before=seasons[0]))
        return
    res = report(*forecasts(feats, pl, seasons, list(CANDIDATES), cache))
    cache.mkdir(parents=True, exist_ok=True)
    saved.write_text(json.dumps(res))
    print(f"validation rule met: {rule_met(res)}")


if __name__ == "__main__":
    main()
