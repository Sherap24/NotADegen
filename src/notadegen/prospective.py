"""Prospective forecasting: assemble inputs held *now*, forecast upcoming fixtures at documented
horizons, and append them (or explicit abstentions) to the ledger; later append outcomes.

Inputs
    * History: the openfootball build in DuckDB (CC0), observed at its ingest time.
    * Current season: the latest *real* (non-synthetic) football-data.org snapshot observed
      before the forecast time, when one exists. It replaces the history rows for its season.
    Without football-data.org data the history's own scheduled fixtures are listed as provisional;
    Premier League forecasts require a provider-confirmed kickoff.

Freshness and completeness errors also cause abstentions. Any warnings are recorded in the ledger.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from notadegen import __version__
from notadegen.availability import PROSPECTIVE_V1, RETRO_V1
from notadegen.evaluation.protocol import ROOT, code_fingerprint, config_hash
from notadegen.evaluation.walkforward import prediction_rows
from notadegen.ingest import football_data_org as fdo
from notadegen.ledger import Ledger, LedgerError, fold_matrix, horizon_for
from notadegen.matches import available_before, match_frame
from notadegen.models import build_model
from notadegen.snapshots import SnapshotStore
from notadegen.timeutil import require_utc

# Model sets used for prospective collection and the dashboard. Baseline v2
# (config/models_v2.json) stays frozen for reproducibility but is not collected: its Elo has the
# opening-weekend defect fixed in v2.1 (docs/model_versions.md).
# candidate_v3_draw and candidate_v4_average are shadow models: collected so they can be judged
# prospectively, never the dashboard default (docs/research/draw_calibration.md,
# docs/research/score_driven_average.md).
MODEL_SETS = {"baseline_v1": ROOT / "config" / "models.json",
              "baseline_v2_1": ROOT / "config" / "models_v2_1.json",
              "candidate_v3_draw": ROOT / "config" / "models_v3_draw_candidate.json",
              "candidate_v4_average": ROOT / "config" / "models_v4_average_candidate.json"}
ALL_MODEL_SETS = {**MODEL_SETS, "baseline_v2": ROOT / "config" / "models_v2.json"}
RESULT_GRACE = timedelta(hours=6)
PROSPECTIVE_V2 = "prospective_v2"
MARKET_KEYS = ("p_home", "p_draw", "p_away", "exp_home", "exp_away", "p_over_1_5",
               "p_over_2_5", "p_over_3_5", "p_btts")


def load_model_sets(paths: dict[str, Path] = MODEL_SETS) -> dict[str, dict]:
    out = {}
    for version, p in paths.items():
        if p.exists():
            doc = json.loads(p.read_text(encoding="utf-8"))
            if doc.get("config_hash") != config_hash(doc["models"]):
                raise RuntimeError(f"{p.name} was edited after freezing")
            out[version] = doc
    return out


@dataclass
class Inputs:
    frame: pd.DataFrame
    as_of: datetime
    source: str  # "football-data.org" | "openfootball-only"
    snapshots: list[dict]
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    current: pd.DataFrame | None = None  # parsed football-data.org rows
    standings: pd.DataFrame | None = None
    competition: str = "PL"
    policy: str = PROSPECTIVE_V1.name

    @property
    def data_snapshot_id(self) -> str:
        if self.policy != PROSPECTIVE_V1.name:
            view = json.dumps([self.policy, self.snapshots], sort_keys=True)
            return hashlib.sha256(view.encode()).hexdigest()[:16]
        ids = sorted(s["snapshot_id"] for s in self.snapshots)
        return hashlib.sha256("|".join(ids).encode()).hexdigest()[:16]


def build_inputs(tables: dict, ingest_run: dict, store: SnapshotStore, as_of: datetime, *,
                 competition: str = "PL") -> Inputs:
    as_of = require_utc(as_of)
    observations = store.list()
    held_at = pd.Timestamp(ingest_run["started_at_utc"]).tz_convert("UTC")
    wanted = set(json.loads(ingest_run.get("snapshot_ids") or "[]"))
    first_seen: dict[str, datetime] = {}
    for snapshot in observations:
        if snapshot.snapshot_id in wanted:
            observed = snapshot.observed_at_utc
            first_seen[snapshot.snapshot_id] = min(
                first_seen.get(snapshot.snapshot_id, observed), observed)
    if first_seen:
        held_at = max(held_at, pd.Timestamp(max(first_seen.values())))
    if held_at >= pd.Timestamp(as_of):
        raise LedgerError("the history build was not available before the forecast time")
    history = match_frame(tables, RETRO_V1)
    snaps = [{"snapshot_id": ingest_run["content_hash"], "source": "openfootball (CC0) build",
              "observed_at_utc": held_at.isoformat()}]
    errors: list[str] = []
    warnings: list[str] = []
    if missing := wanted.difference(first_seen):
        warnings.append(f"warning: {len(missing)} historical input snapshots have no local "
                        "observation metadata. Using the build start and available observations.")
    prefix = fdo.FootballDataOrgClient.url(f"competitions/{competition}/matches")
    # Capture the observation sequence once. Filter the exact current-season URL.
    matches = sorted((s for s in observations if s.source_url == prefix
                      and not s.is_synthetic and s.observed_at_utc < as_of),
                     key=lambda s: s.observed_at_utc, reverse=True)
    snap = matches[0] if matches else None
    policy = PROSPECTIVE_V2 if competition == "PL" else PROSPECTIVE_V1.name
    if snap is None:
        frame = history
        source = "openfootball-only"
        warnings.append("no football-data.org snapshot: using openfootball fixtures, which lag "
                        "current results")
        cur = std = None
    else:
        known = {t["team_id"] for t in tables["team"]}
        rec = fdo.TeamReconciler(known)
        cur, issues = fdo.parse_matches(json.loads(store.read(snap)), snap, rec)
        a = fdo.assess(cur, issues, as_of)
        errors += a.errors
        warnings += a.warnings
        result_observed_at = None
        if policy == PROSPECTIVE_V2:
            def prior_matches():
                for older in matches[1:]:
                    try:
                        raw = store.read(older)
                    except (OSError, RuntimeError):
                        warnings.append(f"warning: could not verify older {competition} matches "
                                        f"snapshot {older.snapshot_id[:12]}")
                        break
                    try:
                        rows, issues = fdo.parse_matches(json.loads(raw), older, rec)
                    except (fdo.SchemaError, json.JSONDecodeError, UnicodeDecodeError):
                        warnings.append(f"warning: malformed older {competition} matches "
                                        f"snapshot {older.snapshot_id[:12]}")
                        break
                    if any(issue.startswith("error") for issue in issues):
                        warnings.append(f"warning: older {competition} matches snapshot "
                                        f"{older.snapshot_id[:12]} has invalid rows")
                        break
                    snaps.append({"snapshot_id": older.snapshot_id, "source": older.source_url,
                                  "observed_at_utc": older.observed_at_utc.isoformat()})
                    yield rows

            result_observed_at = fdo.continuous_result_observations(cur, prior_matches())
        frame, merge_issues = fdo.merge_current(
            history, fdo.to_match_frame(cur, result_observed_at=result_observed_at))
        for m in merge_issues:
            # Historical fixtures missing from the provider mean an identity mismatch (e.g. a
            # misspelled club treated as new): inputs are not trustworthy.
            (errors if "absent from" in m else warnings).append(
                f"{'error' if 'absent from' in m else 'warning'}: {m}")
        snaps.append({"snapshot_id": snap.snapshot_id, "source": snap.source_url,
                      "observed_at_utc": snap.observed_at_utc.isoformat()})
        source = fdo.PROVIDER
        std = None
        sprefix = fdo.FootballDataOrgClient.url(f"competitions/{competition}/standings")
        if (ss := fdo.latest_snapshot(store, sprefix, before=as_of)) is not None:
            try:
                std = fdo.parse_standings(json.loads(store.read(ss)), ss, rec)
            except fdo.SchemaError as exc:
                warnings.append(f"warning: standings unreadable: {exc}")
    newest = frame["season"].max()
    season = frame[frame["season"] == newest]
    ko = season["kickoff_utc"]
    pending = season[season["fthg"].isna() & ko.notna() & (ko < pd.Timestamp(as_of) - RESULT_GRACE)
                     & ~season["status"].isin(["postponed", "cancelled", "suspended"])]
    if len(pending):
        errors.append(f"error: {len(pending)} fixtures of {newest} kicked off more than "
                      f"{RESULT_GRACE} ago without a result in the inputs (stale data)")
    return Inputs(frame, as_of, source, snaps, errors, warnings, cur, std, competition, policy)


def upcoming(inputs: Inputs) -> pd.DataFrame:
    f = inputs.frame
    now = pd.Timestamp(inputs.as_of)
    m = f["fthg"].isna() & f["kickoff_utc"].notna() & (f["kickoff_utc"] > now)
    m &= ~f["status"].isin(["postponed", "cancelled", "suspended", "in_play"])
    return f[m].sort_values("kickoff_utc").reset_index(drop=True)


def pl_kickoff_issue(inputs: Inputs, row: pd.Series) -> str | None:
    """Openfootball times may be explicit but provisional, even at the correct venue time."""
    if inputs.source == "openfootball-only" or (
            inputs.source == fdo.PROVIDER and (inputs.current is None or not
            inputs.current["fixture_id"].eq(row["fixture_id"]).any())):
        return "kickoff is provisional until confirmed by football-data.org"
    known = row.get("kickoff_time_known")
    if pd.isna(known) or not bool(known):
        return "kickoff time is not confirmed by the source"
    return None


# Outcome-side columns of the Champions League frame; never shown to a model at forecast time.
OUTCOME_COLUMNS = ("fthg", "ftag", "status", "result_available_utc", "decided_by", "aet_h",
                   "aet_a", "pen_h", "pen_a", "ht_h", "ht_a")


def collect(ledger: Ledger, inputs: Inputs, model_sets: dict[str, dict], *,
            fixtures: pd.DataFrame | None = None, builder=build_model,
            fingerprint=code_fingerprint) -> dict:
    """Record one forecast (or abstention) per upcoming fixture, model and version in its
    current horizon bucket. Already-recorded keys are skipped, never overwritten.

    ``builder``/``fingerprint`` select the model family: the league defaults, or the Champions
    League ones (``notadegen.cl.models.build_cl_model``, ``cl_code_fingerprint``)."""
    now = inputs.as_of
    todo = upcoming(inputs) if fixtures is None else fixtures
    todo = todo.assign(horizon=[horizon_for(k.to_pydatetime() - now) for k in todo["kickoff_utc"]])
    todo = todo[todo["horizon"].notna()]
    summary = {"as_of": now.isoformat(), "competition": inputs.competition,
               "source": inputs.source, "fixtures": len(todo),
               "recorded": 0, "abstained": 0, "skipped_existing": 0}
    if todo.empty:
        return summary
    train = available_before(inputs.frame, pd.Timestamp(now))
    if not PROSPECTIVE_V1.mode == "prospective":  # pragma: no cover - guard against edits
        raise RuntimeError("prospective policy expected")
    existing = ledger.existing_keys()
    abstain_reasons = list(inputs.errors)
    kickoff_issues = ([pl_kickoff_issue(inputs, row) for _, row in todo.iterrows()]
                      if inputs.competition == "PL" else [None] * len(todo))
    fp = fingerprint()
    if inputs.policy != PROSPECTIVE_V1.name:
        digest = hashlib.sha256(f"{inputs.policy}|{fp}".encode())
        if inputs.competition == "PL":
            for path in (Path(__file__), Path(fdo.__file__)):
                digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
        fp = digest.hexdigest()[:16]
    blind = todo.drop(columns=[c for c in OUTCOME_COLUMNS if c in todo])
    for version, doc in model_sets.items():
        for cfg in doc["models"]:
            name = cfg.get("label", cfg["model"])
            model, fit_error = None, None
            if not abstain_reasons and None in kickoff_issues:
                try:
                    model = builder(cfg).fit(train, pd.Timestamp(now))
                except (ValueError, FloatingPointError) as exc:
                    fit_error = f"model could not be fitted: {exc}"
            for i in range(len(todo)):
                row = todo.iloc[i]
                key = (row["fixture_id"], name, version, row["horizon"],
                       require_utc(row["kickoff_utc"].to_pydatetime()).isoformat())
                if key in existing:
                    summary["skipped_existing"] += 1
                    continue
                rec = _base_record(row, inputs, name, version, doc, cfg, fp)
                reasons = abstain_reasons + ([fit_error] if fit_error else [])
                if issue := kickoff_issues[i]:
                    reasons.append(issue)
                if not reasons:
                    try:
                        m = model.predict_matrix(blind.iloc[[i]])
                        pr = prediction_rows(name, todo.iloc[[i]].drop(columns=["fthg"]), m)
                        rec["markets"] = {k: float(pr.iloc[0][k]) for k in pr.columns
                                          if k.startswith(("p_", "exp_"))}
                        rec["score_matrix"] = fold_matrix(m[0])
                    except (ValueError, FloatingPointError) as exc:
                        reasons = [f"invalid forecast: {exc}"]
                rec["abstained"] = bool(reasons)
                rec["abstain_reasons"] = reasons
                if ledger.add_forecast(rec) is None:
                    summary["skipped_existing"] += 1  # same abstention already on record
                else:
                    summary["abstained" if reasons else "recorded"] += 1
    return summary


def _base_record(row, inputs: Inputs, name: str, version: str, doc: dict, cfg: dict,
                 fp: str) -> dict:
    warnings = list(inputs.warnings)
    known = row.get("kickoff_time_known", True)
    if pd.isna(known) or not bool(known):
        warnings.append("kickoff time not confirmed by the source")
    return {
        "competition": inputs.competition,
        "fixture_id": row["fixture_id"], "season": row["season"],
        "home": row["home"], "away": row["away"], "home_team_id": row["home_team_id"],
        "away_team_id": row["away_team_id"], "kickoff_utc": row["kickoff_utc"],
        "forecast_time_utc": inputs.as_of, "horizon": row["horizon"],
        "lead_hours": round((row["kickoff_utc"].to_pydatetime() - inputs.as_of)
                            .total_seconds() / 3600, 3),
        "model": name, "model_version": version, "config_hash": doc["config_hash"],
        "model_config": cfg, "code_fingerprint": fp, "code_version": __version__,
        "policy": inputs.policy, "source": inputs.source,
        "data": {"data_snapshot_id": inputs.data_snapshot_id, "snapshots": inputs.snapshots},
        "warnings": warnings, "is_synthetic": False,
    }


def record_outcomes(ledger: Ledger, inputs: Inputs) -> int:
    """Append final results for forecast fixtures that the inputs now show as finished."""
    f = ledger.forecasts()
    if f.empty:
        return 0
    wanted = set(f["fixture_id"])
    fr = inputs.frame
    done = fr[fr["fixture_id"].isin(wanted) & fr["fthg"].notna()]
    snap_by_fixture = {}
    if inputs.current is not None:
        snap_by_fixture = dict(zip(inputs.current["fixture_id"], inputs.current["snapshot_id"],
                                   strict=True))
    provider_observed = (
        dict(zip(inputs.current["fixture_id"], inputs.current["observed_at_utc"], strict=True))
        if inputs.policy == PROSPECTIVE_V2 and inputs.current is not None else {}
    )
    history_observed = pd.Timestamp(inputs.snapshots[0]["observed_at_utc"]).to_pydatetime()
    n = 0
    for r in done.itertuples():
        kickoff = r.kickoff_utc.to_pydatetime()
        if r.fixture_id in snap_by_fixture:  # football-data.org: real availability time
            observed = pd.Timestamp(r.result_available_utc).to_pydatetime()
            if r.fixture_id in provider_observed:
                if observed >= inputs.as_of:
                    continue  # Publication-delay gate is independent of the cited observation.
                observed = provider_observed[r.fixture_id].to_pydatetime()
                if observed <= kickoff:
                    continue
        else:  # openfootball: we only held it from the build's real retrieval time
            observed = history_observed
        if observed >= inputs.as_of:  # not yet usable at this run's time
            continue
        out = ledger.add_outcome(
            fixture_id=r.fixture_id, fthg=int(r.fthg), ftag=int(r.ftag), status=r.status,
            observed_at_utc=(observed if r.fixture_id in provider_observed else
                             max(observed, kickoff + timedelta(seconds=1))),
            snapshot_id=snap_by_fixture.get(r.fixture_id), source=inputs.source,
            kickoff_utc=kickoff)
        n += out is not None
    return n


COHORT_FIELDS = ("competition", "horizon", "policy", "code_fingerprint")


def forecast_cohorts(forecasts: pd.DataFrame) -> pd.DataFrame:
    """Supply display metadata for older records without changing the ledger."""
    defaults = {"competition": "PL", "policy": "unknown", "code_fingerprint": "unknown"}
    return forecasts.assign(**forecasts.reindex(columns=defaults).fillna(defaults))


def prospective_summary(ledger: Ledger, *, n_boot: int = 500) -> dict:
    """Paired metrics for resolved forecasts sharing a competition, horizon and provenance."""
    from notadegen.evaluation.metrics import summarize
    s = ledger.scored()
    out = {"n_forecasts": len(s), "by_cohort": [], "by_horizon": {}, "by_competition": {}}
    if s.empty:
        return out
    s = forecast_cohorts(s).assign(model=s["model"] + "@" + s["model_version"])
    for (competition, horizon), rows in s.groupby(["competition", "horizon"]):
        cohorts = rows.groupby(["policy", "code_fingerprint"])
        for (policy, fingerprint), g in cohorts:
            by_model = g.groupby("model")["fixture_id"].nunique().to_dict()
            coverage = g.groupby("fixture_id")["model"].nunique()
            rep = {"n_fixtures": 0, "models": {}}
            if coverage.eq(len(by_model)).any():
                baseline = next((m for m in by_model if m.startswith("naive@")), None)
                rep = summarize(g, baseline=baseline or next(iter(by_model)), n_boot=n_boot)
            out["by_cohort"].append({"competition": competition, "horizon": horizon,
                                     "policy": policy, "code_fingerprint": fingerprint,
                                     "resolved_fixtures_by_model": by_model, **rep})
            if cohorts.ngroups == 1:  # compatibility views for unambiguous buckets only
                out["by_competition"].setdefault(competition, {})[horizon] = rep
                if competition == "PL":
                    out["by_horizon"][horizon] = rep
    return out
