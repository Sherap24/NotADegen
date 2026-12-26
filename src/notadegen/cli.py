"""Command line: ``uv run notadegen <command>``.

ingest      fetch pinned openfootball files (or import local clones), build and store tables
verify      rebuild from the stored raw snapshots and compare hashes with the last ingest
coverage    print season coverage, reconciliation and freshness
tune        dev-split grid search (writes data/reports/tuning_dev.json)
freeze      write config/models.json from the tuning results (best dev log loss per model)
evaluate    walk-forward evaluation of the frozen config on a split
reconcile-football-data   compare personally downloaded football-data.co.uk CSVs

Sprint 2 (M3/M4):
fetch-current      fetch football-data.org fixtures, results and standings (needs the API key)
current-status     freshness and completeness of the latest football-data.org snapshot
import-research    validate and append source-linked research evidence (JSON or CSV)
collect            record prospective forecasts (or abstentions) in the append-only ledger
record-outcomes    append observed results for ledger fixtures
ledger             verify the ledger hash chain and print prospective metrics
tune-v2            dev-split selection of the Baseline v2 totals shrinkage
cl-ingest          Champions League history 2011/12-2025/26 (separate from the PL tables)
cl-evaluate        Champions League backtest (own splits, config and test log)
cl-ingest-domestic domestic top flights for the CL v2 global Elo
import-match-stats research-only shots/corners/cards/odds from hand-downloaded CSVs
probe-fields       one request: which lineup/statistics fields your football-data.org plan returns
audit-current      live football-data.org data vs history: conflicts, identity, freshness
scheduled-run      one unattended run: lock, fetch, collect, verify, back up, log
availability-outlook   upcoming fixtures: how reported absences could move each side (scenario)
availability-evaluate  score the availability scenario against resolved ledger forecasts
apifootball-backfill   cache API-Football injury lists and player stats (free plan, resumable)

combos             price combinations of soccer contracts: slate, prices, price, check, evidence

Champions League live (v1.0): ``--competition CL`` on fetch-current, current-status,
audit-current, collect and record-outcomes; scheduled-run covers ``--competitions PL,CL``
(default), PL first, and a CL failure never stops the PL run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from notadegen.availability import RETRO_V1


def data_dir(args) -> Path:
    return Path(args.data_dir or os.environ.get("NOTADEGEN_DATA_DIR") or "data")


def reports_dir(args) -> Path:
    p = data_dir(args) / "reports"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _json_default(o):
    if hasattr(o, "isoformat"):
        return o.isoformat()
    return str(o)


def load_tables(args) -> dict:
    from notadegen.store import DB_NAME, read_tables
    db = data_dir(args) / DB_NAME
    if not db.exists():
        sys.exit(f"no database at {db}; run `notadegen ingest` first")
    return read_tables(db)


def load_frame(args):
    from notadegen.matches import match_frame
    return match_frame(load_tables(args), RETRO_V1)


def print_coverage(rows: list[dict]) -> None:
    head = ("season", "sources", "fixtures", "results_ft", "ht_coverage", "kickoff_time_known",
            "last_result_date", "past_without_result", "ft_agreement", "errors")
    print(" | ".join(head))
    for r in rows:
        cells = []
        for h in head:
            v = r[h]
            cells.append(f"{v:.1%}" if isinstance(v, float) else "-" if v is None else str(v))
        print(" | ".join(cells))


def cmd_ingest(args) -> int:
    from notadegen.ingest.sources import ENGLAND, FOOTBALL_JSON, acquire, epl_files
    from notadegen.pipeline import build
    from notadegen.quality import coverage_rows
    from notadegen.snapshots import SnapshotStore
    from notadegen.store import DB_NAME, write_build

    started = datetime.now(UTC)
    store = SnapshotStore(data_dir(args))
    refs = {}
    if args.latest:
        refs = {ENGLAND: "master", FOOTBALL_JSON: "master"}
    local = {}
    if args.england_dir:
        local[ENGLAND] = Path(args.england_dir)
    if args.json_dir:
        local[FOOTBALL_JSON] = Path(args.json_dir)
    pairs = acquire(store, epl_files(args.first_season, args.last_season), refs=refs,
                    local_dirs=local)
    result = build([(f, store.read(s), s) for f, s in pairs])
    run = result.ingest_run_row(started)
    write_build(data_dir(args) / DB_NAME, result, run)
    rows = coverage_rows(result.tables, result.stats, started.date())
    report = {"run": run, "full_hash": result.full_hash, "coverage": rows,
              "issues_by_check": _issue_counts(result.tables["data_issue"])}
    (reports_dir(args) / "ingest_report.json").write_text(
        json.dumps(report, indent=1, default=_json_default), encoding="utf-8")
    print_coverage(rows)
    print(f"\ncontent hash {result.content_hash}\nfull hash    {result.full_hash}")
    print(f"issues: {report['issues_by_check']}")
    return 0


def _issue_counts(issues: list[dict]) -> dict:
    out: dict[str, int] = {}
    for i in issues:
        k = f"{i['check_name']}:{i['severity']}"
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items()))


def cmd_verify(args) -> int:
    from notadegen.ingest.sources import epl_files
    from notadegen.pipeline import build
    from notadegen.snapshots import SnapshotStore
    from notadegen.store import DB_NAME, latest_run

    run = latest_run(data_dir(args) / DB_NAME)
    if run is None:
        sys.exit("no ingest run recorded")
    store = SnapshotStore(data_dir(args))
    wanted = set(json.loads(run["snapshot_ids"]))
    by_url = {}
    for s in store.list():  # latest observation of each wanted snapshot, keyed by URL path
        if s.snapshot_id in wanted:
            by_url[s.source_url.split("/", 6)[-1]] = s
    files = {f.path: f for f in epl_files(1990, 2100)}
    pairs = []
    for path, f in files.items():
        snap = next((s for k, s in by_url.items() if k.endswith(path)), None)
        if snap is not None:
            pairs.append((f, store.read(snap), snap))  # read() re-checks every sha256
    result = build(pairs)
    stored = json.loads(run["table_hashes"])
    bad = [t for t, h in result.table_hashes.items() if stored.get(t) != h]
    print(f"rebuilt from {len(pairs)} snapshots; content hash {result.content_hash}")
    print(f"recorded content hash {run['content_hash']}")
    if bad or result.content_hash != run["content_hash"]:
        print(f"MISMATCH in tables: {bad}")
        return 1
    print("OK: rebuild is identical")
    return 0


def cmd_coverage(args) -> int:
    from notadegen.store import DB_NAME
    rep = data_dir(args) / "reports" / "ingest_report.json"
    if not rep.exists():
        sys.exit(f"no report at {rep}; run `notadegen ingest`")
    report = json.loads(rep.read_text(encoding="utf-8"))
    print_coverage(report["coverage"])
    started = report["run"]["started_at_utc"]
    print(f"\ndatabase {data_dir(args) / DB_NAME}; ingest started {started}")
    return 0


def cmd_tune(args) -> int:
    from notadegen.evaluation.metrics import METRICS, per_match_losses
    from notadegen.evaluation.protocol import GRIDS, SPLITS
    from notadegen.evaluation.walkforward import walk_forward

    df = load_frame(args)
    results = []
    for family, grid in GRIDS.items():
        for cfg in grid:
            p = walk_forward(df, [cfg], SPLITS["dev"])
            ok = p[~p["abstained"]]
            losses = per_match_losses(ok)
            r = {"cfg": cfg, "n": len(ok), "abst": int(p["abstained"].sum()),
                 **{k: float(losses[k].mean()) for k in METRICS}}
            print(family, json.dumps(r))
            results.append(r)
    (reports_dir(args) / "tuning_dev.json").write_text(json.dumps(results, indent=1))
    return 0


def cmd_freeze(args) -> int:
    from notadegen.evaluation.protocol import freeze
    results = json.loads(Path(args.tuning).read_text(encoding="utf-8"))
    best = {}
    for r in results:
        fam = r["cfg"]["model"]
        if fam not in best or r["logloss_1x2"] < best[fam]["logloss_1x2"]:
            best[fam] = r
    models = [best[f]["cfg"] for f in ("naive", "poisson", "dixon_coles", "elo") if f in best]
    doc = freeze(models, "lowest mean 1X2 log loss on the dev split (2001/02-2022/23)")
    print(json.dumps(doc, indent=2))
    return 0


def cmd_evaluate(args) -> int:
    from notadegen.evaluation.metrics import summarize
    from notadegen.evaluation.protocol import (
        SPLITS,
        code_fingerprint,
        config_hash,
        guard_test,
        load_config,
        log_test_run,
        test_status,
    )
    from notadegen.evaluation.walkforward import walk_forward
    from notadegen.prospective import ALL_MODEL_SETS
    cfg = load_config(ALL_MODEL_SETS[args.model_version])
    guard_test(cfg)
    if args.split == "test" and args.model_version != "baseline_v1":
        print("NOTE: 2025/26 was already opened for Baseline v1; for later model versions it is "
              "a previously seen season, not an untouched test set.")
    if args.split == "test" and not args.confirm_frozen:
        sys.exit("the test split is evaluated only for a frozen config: pass --confirm-frozen "
                 f"{cfg['config_hash']} after re-reading config/models.json")
    if args.split == "test" and args.confirm_frozen != cfg["config_hash"]:
        sys.exit("--confirm-frozen does not match config/models.json")
    df = load_frame(args)
    preds = walk_forward(df, cfg["models"], SPLITS[args.split])
    summary = summarize(preds, n_boot=args.n_boot)
    data_hash = _data_content_hash(args)
    summary.update({"split": args.split, "config_hash": cfg["config_hash"],
                    "model_version": args.model_version,
                    "code_fingerprint": code_fingerprint(), "data_content_hash": data_hash,
                    "availability_policy": RETRO_V1.name, "horizon": "T-24h",
                    "label": "retrospective backtest on data downloaded after the fact",
                    "generated_at_utc": datetime.now(UTC).isoformat(timespec="seconds")})
    body = json.dumps(summary, indent=1, default=_json_default, sort_keys=True)
    if args.split == "test":
        log_test_run(cfg, hashlib.sha256(body.encode()).hexdigest()[:16],
                     data_content_hash=data_hash, policy=RETRO_V1.name)
    summary["test_set_status"] = test_status(config_hash(cfg["models"]))
    if args.model_version != "baseline_v1":
        summary["test_set_note"] = (
            "This model version was designed after the 2025/26 test results of Baseline v1 "
            "were seen; its 2025/26 numbers are not from an untouched test set. Only "
            "prospective ledger forecasts are genuinely out of sample.")
    sfx = "" if args.model_version == "baseline_v1" else f"_{args.model_version}"
    out = reports_dir(args) / f"eval_{args.split}{sfx}.json"
    out.write_text(json.dumps(summary, indent=1, default=_json_default), encoding="utf-8")
    preds.to_csv(reports_dir(args) / f"predictions_{args.split}{sfx}.csv", index=False)
    for m, r in summary["models"].items():
        print(f"{m:12s} logloss_1x2 {r['logloss_1x2']['mean']:.4f} "
              f"[{r['logloss_1x2']['ci95'][0]:.4f}, {r['logloss_1x2']['ci95'][1]:.4f}]  "
              f"rps {r['rps_1x2']['mean']:.4f}  total {r['logloss_total']['mean']:.4f}")
    print(f"n={summary['n_fixtures']} -> {out}")
    return 0


def _data_content_hash(args) -> str | None:
    rep = data_dir(args) / "reports" / "ingest_report.json"
    if not rep.exists():
        return None
    return json.loads(rep.read_text(encoding="utf-8"))["run"]["content_hash"]


def cmd_report(args) -> int:
    """Re-summarise saved predictions (no refitting, no new forecasts): for metric changes."""
    import pandas as pd

    from notadegen.evaluation.metrics import summarize
    path = reports_dir(args) / f"eval_{args.split}.json"
    old = json.loads(path.read_text(encoding="utf-8"))
    preds = pd.read_csv(reports_dir(args) / f"predictions_{args.split}.csv",
                        parse_dates=["kickoff_utc", "forecast_time_utc", "anchor_utc"])
    summary = summarize(preds, n_boot=args.n_boot)
    keep = ("split", "config_hash", "code_fingerprint", "data_content_hash",
            "availability_policy", "horizon", "label", "generated_at_utc", "test_set_status")
    summary.update({k: old[k] for k in keep if k in old})
    summary["resummarized_at_utc"] = datetime.now(UTC).isoformat(timespec="seconds")
    path.write_text(json.dumps(summary, indent=1, default=_json_default), encoding="utf-8")
    print(f"re-summarised {len(preds)} saved forecasts -> {path}")
    return 0


def cmd_reconcile_fd(args) -> int:
    from notadegen.ingest.football_data import reconcile_folder
    df = load_frame(args)
    tables = load_tables(args)
    times = {f["fixture_id"]: f["kickoff_time_local"] for f in tables["fixture"]
             if f["source"] == "reconciled"}
    recs = [{**r, "kickoff_time_local": times.get(r["fixture_id"])}
            for r in df.dropna(subset=["fthg"]).to_dict("records")]
    for r in recs:
        r["fthg"], r["ftag"] = int(r["fthg"]), int(r["ftag"])
    res = reconcile_folder(Path(args.dir), recs)
    print(f"files {res.files}, rows {res.rows}, matched {res.matched}, FT agreement "
          f"{res.agreement}, kickoff time agreement {res.time_agree}/{res.time_compared}")
    for line in res.mismatches[:50]:
        print("MISMATCH", line)
    for line in res.unmatched[:20]:
        print("UNMATCHED", line)
    return 0


# --- Sprint 2 commands --------------------------------------------------------------------------
def _store(args):
    from notadegen.snapshots import SnapshotStore
    return SnapshotStore(data_dir(args))


def _known_teams(args) -> set[str]:
    return {t["team_id"] for t in load_tables(args)["team"]}


def cmd_fetch_current(args) -> int:
    from notadegen.ingest import football_data_org as fdo
    from notadegen.timeutil import utc_now
    if args.competition == "CL":
        return _fetch_current_cl(args)
    store = _store(args)
    known = _known_teams(args)
    if args.from_file:
        # A response saved by hand (e.g. downloaded in a browser with your key). Observed now.
        res = fdo.load_snapshot_file(
            store, Path(args.from_file), synthetic=args.synthetic,
            source_url=fdo.FootballDataOrgClient.url(f"competitions/{args.competition}/matches",
                                                     {"season": args.season} if args.season
                                                     else None))
        teams = fdo.TeamReconciler(known)
        matches, issues = fdo.parse_matches(res.data, res.snapshot, teams)
        a = fdo.assess(matches, issues, utc_now())
        print(f"imported {len(matches)} matches from {args.from_file} "
              f"(synthetic={args.synthetic})")
    else:
        key = fdo.load_api_key()
        client = fdo.FootballDataOrgClient(key, store)
        try:
            cur = fdo.fetch_current(client, known, competition=args.competition,
                                    season=args.season, use_cache=not args.no_cache)
        except fdo.CredentialsMissing as exc:
            sys.exit(str(exc))
        except fdo.ApiError as exc:
            sys.exit(f"football-data.org request failed: {exc}")
        matches, a = cur.matches, cur.assessment
        print(f"fetched {len(matches)} matches, {len(cur.standings)} standing rows "
              f"({client.requests_sent} requests)")
    rep = {"assessment": a.as_dict(), "n_matches": len(matches)}
    (reports_dir(args) / "current_report.json").write_text(
        json.dumps(rep, indent=1, default=_json_default), encoding="utf-8")
    _print_assessment(a)
    return 0 if a.ok else 2


def _fetch_current_cl(args) -> int:
    from notadegen.cl import live
    from notadegen.ingest import football_data_org as fdo
    from notadegen.timeutil import utc_now
    store = _store(args)
    try:
        history, _ = live.load_history(data_dir(args), store)
    except FileNotFoundError as exc:
        sys.exit(str(exc))
    if args.from_file:
        res = fdo.load_snapshot_file(store, Path(args.from_file), synthetic=args.synthetic,
                                     source_url=live.matches_url(args.season))
        rec = live.ClTeamReconciler(live.history_index(history))
        matches, issues = live.parse_cl_matches(res.data, res.snapshot, rec)
        a = fdo.assess(matches, issues, utc_now(), profile=fdo.PROFILES["CL"])
        print(f"imported {len(matches)} CL matches from {args.from_file} "
              f"(synthetic={args.synthetic})")
    else:
        client = fdo.FootballDataOrgClient(fdo.load_api_key(), store)
        try:
            cur = live.fetch_cl_current(client, history, season=args.season,
                                        use_cache=not args.no_cache)
        except fdo.CredentialsMissing as exc:
            sys.exit(str(exc))
        except fdo.ApiError as exc:
            sys.exit(f"football-data.org request failed: {exc}")
        matches, a = cur.matches, cur.assessment
        print(f"fetched {len(matches)} CL matches with decided clubs, {len(cur.standings)} "
              f"standing rows ({client.requests_sent} requests)")
    rep = {"competition": "CL", "assessment": a.as_dict(), "n_matches": len(matches)}
    (reports_dir(args) / "current_report_CL.json").write_text(
        json.dumps(rep, indent=1, default=_json_default), encoding="utf-8")
    _print_assessment(a)
    return 0 if a.ok else 2


def _print_assessment(a) -> None:
    print(f"ok={a.ok} observed={a.observed_at_utc} age_h={a.age_hours} fixtures={a.n_fixtures} "
          f"teams={a.n_teams} played={a.n_played} postponed={a.n_postponed} "
          f"results_pending={a.results_pending} new_teams={a.new_teams}")
    for e in a.errors + a.warnings:
        print(" ", e)


def cmd_current_status(args) -> int:
    from notadegen.ingest import football_data_org as fdo
    from notadegen.timeutil import utc_now
    store = _store(args)
    if args.competition == "CL":
        from notadegen.cl import live
        try:
            history, _ = live.load_history(data_dir(args), store)
        except FileNotFoundError as exc:
            sys.exit(str(exc))
        got = live.parse_held(store, history, utc_now(), allow_synthetic=True)
        if got is None:
            sys.exit("no CL snapshot yet; run `notadegen fetch-current --competition CL`")
        _, parsed, issues, *_ = got
        _print_assessment(fdo.assess(parsed, issues, utc_now(), profile=fdo.PROFILES["CL"]))
        return 0
    prefix = fdo.FootballDataOrgClient.url(f"competitions/{args.competition}/matches")
    snap = fdo.latest_snapshot(store, prefix, allow_synthetic=True)  # current-season URL
    if snap is None:
        sys.exit("no football-data.org snapshot yet; run `notadegen fetch-current`")
    matches, issues = fdo.parse_matches(json.loads(store.read(snap)), snap,
                                        fdo.TeamReconciler(_known_teams(args)))
    _print_assessment(fdo.assess(matches, issues, utc_now()))
    return 0


def cmd_import_research(args) -> int:
    from notadegen.research import EvidenceStore, parse_file
    st = EvidenceStore(data_dir(args) / "research" / "evidence.jsonl")
    res = st.import_items(parse_file(Path(args.file)), source_file=args.file)
    for e in res["errors"]:
        print("REJECTED", e)
    print(f"imported {res['imported']}, duplicates {res['duplicates']}, "
          f"errors {len(res['errors'])} (nothing is imported if any item is invalid)")
    return 1 if res["errors"] else 0


def _ledger(args):
    from notadegen.ledger import Ledger
    return Ledger(data_dir(args) / "ledger" / "forecasts.jsonl")


def _inputs(args):
    from notadegen.prospective import build_inputs
    from notadegen.store import DB_NAME, read_build
    from notadegen.timeutil import utc_now
    if getattr(args, "competition", "PL") == "CL":
        from notadegen.cl.live import build_cl_inputs
        try:
            return build_cl_inputs(data_dir(args), _store(args), utc_now())
        except FileNotFoundError as exc:
            sys.exit(str(exc))
    db = data_dir(args) / DB_NAME
    if not db.exists():
        sys.exit(f"no database at {db}; run `notadegen ingest` first")
    tables, run = read_build(db)
    if run is None:
        sys.exit("no ingest run recorded; run `notadegen ingest`")
    return build_inputs(tables, run, _store(args), utc_now())


def cmd_collect(args) -> int:
    from notadegen.prospective import collect, load_model_sets, record_outcomes
    inputs = _inputs(args)
    led = _ledger(args)
    n_out = record_outcomes(led, inputs)
    if inputs.competition == "CL":
        from notadegen.cl.live import collect_cl
        summary = collect_cl(led, inputs)
    else:
        summary = collect(led, inputs, load_model_sets())
    summary["outcomes_appended"] = n_out
    summary["inputs_ok"] = not inputs.errors
    print(json.dumps(summary, indent=1))
    if inputs.errors:
        # competition-level: every forecast in the window abstains with these reasons, which
        # is separate from the per-forecast "abstained" count (0 when no fixture is in the
        # window)
        print(f"COMPETITION BLOCKED ({inputs.competition}): inputs inadequate; "
              f"{summary.get('fixtures', 0)} fixtures in the forecast window")
    for e in inputs.errors:
        print("BLOCKING REASON", e)
    for w in inputs.warnings:
        print("WARNING", w)
    return 0


def cmd_record_outcomes(args) -> int:
    from notadegen.prospective import record_outcomes
    print(f"appended {record_outcomes(_ledger(args), _inputs(args))} outcome records")
    return 0


def cmd_ledger(args) -> int:
    from notadegen.prospective import prospective_summary
    led = _ledger(args)
    ok, msg, head = led.verify()
    print(f"ledger {led.path}: {'OK' if ok else 'BROKEN'} ({msg}); head {head[:16]}; "
          f"{len(led.records())} records")
    if not ok:
        return 1
    summ = prospective_summary(led, n_boot=args.n_boot)
    (reports_dir(args) / "prospective_report.json").write_text(
        json.dumps(summ, indent=1, default=_json_default), encoding="utf-8")
    print(f"resolved forecasts: {summ['n_forecasts']}")
    for cohort in summ["by_cohort"]:
        print(f"  {cohort['competition']} {cohort['horizon']} · {cohort['policy']} · "
              f"{cohort['code_fingerprint']} · {cohort['n_fixtures']} shared fixtures")
        if not cohort["models"]:
            print("    No shared fixtures across models.")
        for model, metrics in cohort["models"].items():
            print(f"    {model:28s} logloss_1x2 {metrics['logloss_1x2']['mean']:.4f}")
    return 0


def _evidence(args):
    from notadegen.research import EvidenceStore
    return EvidenceStore(data_dir(args) / "research" / "evidence.jsonl").frame()


def cmd_availability_outlook(args) -> int:
    import pandas as pd

    from notadegen.absences import LABEL, outlook
    from notadegen.prospective import upcoming
    from notadegen.timeutil import utc_now
    inputs = _inputs(args)
    now = pd.Timestamp(utc_now())
    up = upcoming(inputs)
    up = up[up["kickoff_utc"] <= now + pd.Timedelta(days=args.days)]
    if up.empty:
        print(f"no fixtures in the next {args.days} days")
        return 0
    out = outlook(_evidence(args), up, as_of=now)
    path = reports_dir(args) / f"availability_outlook_{inputs.competition}.csv"
    out.to_csv(path, index=False, lineterminator="\n")
    print(LABEL)
    with pd.option_context("display.width", 200, "display.max_columns", 20,
                           "display.max_colwidth", 60):
        print(out.drop(columns=["players"]).to_string(index=False))
    print(f"\nwritten {path}. net_gd_* = goal-difference effect for the team (negative = "
          "weakened), net of the opponent's absences. 'no availability data' means nothing was "
          "imported for that team; it is NOT assumed to be at full strength.")
    return 0


def cmd_availability_evaluate(args) -> int:
    from notadegen.absences import evaluate_ledger
    led = _ledger(args)
    ok, msg, _ = led.verify()
    if not ok:
        sys.exit(f"ledger broken: {msg}")
    scored = led.scored()
    if scored.empty:
        print("no resolved ledger forecasts yet")
        return 0
    mats = {r["record_hash"]: r["score_matrix"] for r in led.records()
            if r["kind"] == "forecast" and not r["abstained"]}
    rep = evaluate_ledger(scored.set_index("record_hash", drop=False), mats, _evidence(args),
                          n_boot=args.n_boot)
    (reports_dir(args) / "availability_evaluation.json").write_text(
        json.dumps(rep, indent=1, default=_json_default), encoding="utf-8")
    print(json.dumps({k: v for k, v in rep.items() if k != "by_model"}, indent=1,
                     default=_json_default))
    return 0


def cmd_apifootball_backfill(args) -> int:
    from notadegen.ingest import api_football as af
    key = af.load_key()
    if not key:
        sys.exit(f"{af.ENV_KEY} is not set. Set it as a Windows user environment variable "
                 "(see docs/research/injury_impact.md) and open a new PowerShell window.")
    try:
        res = af.backfill(af.Client(key), data_dir(args), budget=args.budget)
    except af.ApiFootballError as exc:
        sys.exit(f"API-Football: {exc}")
    print(json.dumps(res, indent=1))
    print("all files saved; run scripts/backtest_availability.py" if res["complete"] else
          "not finished: run the same command again tomorrow (free plan: 100 requests a day)")
    return 0


def cmd_tune_v2(args) -> int:
    from notadegen.evaluation.protocol import SPLITS
    from notadegen.evaluation.shrink_tuning import base_rates_walk, dispersion_ratio, grid_losses
    from notadegen.prospective import load_model_sets
    df = load_frame(args)
    doc = load_model_sets()["baseline_v2_1"]
    out = []
    for cfg in doc["models"]:
        if cfg["model"] == "naive":
            continue
        base = {k: v for k, v in cfg.items()
                if k not in ("label", "totals_shrink", "league_half_life_days")}
        rates = base_rates_walk(df, base, SPLITS["dev"])
        g = grid_losses(rates, cfg["model"])
        g["dispersion_ratio"] = dispersion_ratio(rates)
        out.append(g)
        best = g.sort_values("logloss_exact_score").iloc[0]
        print(cfg["model"], best[["totals_shrink", "league_half_life_days",
                                  "logloss_exact_score"]].to_dict())
    import pandas as pd
    pd.concat(out).to_csv(reports_dir(args) / "tuning_v2_dev.csv", index=False)
    return 0


def cmd_cl_ingest(args) -> int:
    from notadegen.cl.build import build_frame, save_frame
    from notadegen.cl.source import CL_PINNED_REF, CL_REPO, cl_files
    from notadegen.ingest.sources import acquire

    store = _store(args)
    local = {CL_REPO: Path(args.cl_dir)} if args.cl_dir else {}
    pairs = acquire(store, cl_files(), refs={CL_REPO: CL_PINNED_REF}, local_dirs=local)
    frame, report = build_frame([(f.season_label, store.read(s)) for f, s in pairs])
    report["snapshot_ids"] = [s.snapshot_id for _, s in pairs]
    report["source_urls"] = sorted({s.source_url.rsplit("/", 2)[0] for _, s in pairs})
    save_frame(frame, data_dir(args) / "cl" / "cl_matches.csv")
    (reports_dir(args) / "cl_ingest.json").write_text(
        json.dumps(report, indent=1, default=_json_default), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items()
                      if k not in ("issues", "snapshot_ids", "aliases_used")}, indent=1,
                     default=_json_default))
    for i in report["issues"]:
        print(i["severity"].upper(), i["season"], i["message"])
    errors = [i for i in report["issues"] if i["severity"] == "error"]
    return 1 if errors else 0


def cmd_cl_ingest_domestic(args) -> int:
    from notadegen.cl.build import load_frame
    from notadegen.cl.global_elo import DOMESTIC_PINNED_REF, ingest_domestic
    cl_path = data_dir(args) / "cl" / "cl_matches.csv"
    if not cl_path.exists():
        sys.exit("no CL data: run `notadegen cl-ingest` first")
    rep = ingest_domestic(_store(args), data_dir(args),
                          local_dir=Path(args.domestic_dir) if args.domestic_dir else None,
                          cl_frame=load_frame(cl_path),
                          ref="master" if args.latest else DOMESTIC_PINNED_REF)
    rep["file_sha256"] = hashlib.sha256(
        (data_dir(args) / "cl" / "domestic_matches.csv").read_bytes()).hexdigest()
    (reports_dir(args) / "cl_domestic_ingest.json").write_text(
        json.dumps(rep, indent=1, default=_json_default), encoding="utf-8")
    print(json.dumps({k: v for k, v in rep.items() if k not in ("issues", "snapshot_ids")},
                     indent=1, default=_json_default)[:3000])
    print(f"file_sha256 {rep['file_sha256']}")
    errors = [i for i in rep.get("issues", []) if i.get("severity") == "error"]
    for i in rep.get("issues", [])[:50]:
        print(i.get("severity", "").upper(), i.get("message"))
    return 1 if errors else 0


def cmd_import_match_stats(args) -> int:
    from notadegen.match_stats import cli_import
    return cli_import(Path(args.dir), data_dir(args),
                      allow_other_divisions=args.allow_other_divisions)


def cmd_cl_evaluate(args) -> int:
    from notadegen.cl.build import content_hash, load_frame
    from notadegen.cl.evaluate import (
        CL_SPLITS,
        cl_code_fingerprint,
        cl_test_status,
        cl_walk_forward,
        load_cl_config,
        log_cl_test_run,
    )
    from notadegen.cl.global_elo import DomesticDataMissing
    from notadegen.cl.live import CL_MODEL_SETS
    from notadegen.evaluation.metrics import summarize
    cfg_path = CL_MODEL_SETS[args.model_version]
    cfg = load_cl_config(cfg_path)
    if args.split == "test" and args.confirm_frozen != cfg["config_hash"]:
        sys.exit("the CL test split is evaluated only for the frozen config: pass "
                 f"--confirm-frozen {cfg['config_hash']} after re-reading "
                 f"config/{cfg_path.name}")
    path = data_dir(args) / "cl" / "cl_matches.csv"
    if not path.exists():
        sys.exit("no CL data: run `notadegen cl-ingest` first")
    df = load_frame(path)
    try:
        preds = cl_walk_forward(df, cfg["models"], CL_SPLITS[args.split])
    except DomesticDataMissing as exc:
        sys.exit(f"{exc} (cl-evaluate stops rather than drop a configured model)")
    summary = summarize(preds, n_boot=args.n_boot)
    if summary["excluded_models"]:
        sys.exit("models produced no forecasts, so no report is written and no test run is "
                 f"logged: {summary['excluded_models']}")
    dom = data_dir(args) / "cl" / "domestic_matches.csv"
    dom_sha = hashlib.sha256(dom.read_bytes()).hexdigest() \
        if any(m["model"] == "elo_global" for m in cfg["models"]) and dom.exists() else None
    summary.update({"competition": "UEFA Champions League", "domestic_sha256": dom_sha,
                    "split": args.split,
                    "target": "90-minute score, non-neutral matches",
                    "model_version": cfg["version"], "config_hash": cfg["config_hash"],
                    "code_fingerprint": cl_code_fingerprint(),
                    "data_content_hash": content_hash(df), "horizon": "T-24h",
                    "label": "retrospective backtest on data downloaded after the fact",
                    "generated_at_utc": datetime.now(UTC).isoformat(timespec="seconds")})
    body = json.dumps(summary, indent=1, default=_json_default, sort_keys=True)
    if args.split == "test":
        log_cl_test_run(cfg, hashlib.sha256(body.encode()).hexdigest()[:16],
                        summary["data_content_hash"], domestic_sha256=dom_sha)
    summary["test_set_status"] = cl_test_status(cfg["config_hash"])
    sfx = "" if args.model_version == "cl_v1" else f"_{args.model_version}"
    out = reports_dir(args) / f"cl_eval_{args.split}{sfx}.json"
    out.write_text(json.dumps(summary, indent=1, default=_json_default), encoding="utf-8")
    preds.to_csv(reports_dir(args) / f"cl_predictions_{args.split}{sfx}.csv", index=False)
    for m, r in summary["models"].items():
        d = r["logloss_1x2"].get("diff_vs_naive")
        extra = f"  vs naive {d['mean']:+.4f} [{d['ci95'][0]:+.4f}, {d['ci95'][1]:+.4f}]" \
            if d else ""
        print(f"{m:16s} logloss_1x2 {r['logloss_1x2']['mean']:.4f}{extra}  "
              f"rps {r['rps_1x2']['mean']:.4f}  total {r['logloss_total']['mean']:.4f}")
    print(f"n={summary['n_fixtures']} -> {out}")
    return 0


def cmd_probe_fields(args) -> int:
    from notadegen.audit.fdo_probe import probe
    from notadegen.ingest import football_data_org as fdo
    store = _store(args)
    url = fdo.FootballDataOrgClient.url(f"competitions/{args.competition}/matches")
    snap = fdo.latest_snapshot(store, url)
    if snap is None:
        sys.exit(f"no stored {args.competition} matches snapshot: run "
                 f"`notadegen fetch-current --competition {args.competition}` first")
    try:
        client = fdo.FootballDataOrgClient(fdo.load_api_key(), store)
        rep = probe(client, args.competition, json.loads(store.read(snap)))
    except fdo.CredentialsMissing as exc:
        sys.exit(str(exc))
    except fdo.ApiError as exc:
        sys.exit(f"football-data.org request failed: {exc}")
    path = reports_dir(args) / f"fdo_field_probe_{args.competition}.json"
    path.write_text(json.dumps(rep, indent=1), encoding="utf-8")
    if "error" in rep:
        sys.exit(rep["error"])
    for name, cov in rep["single_match_endpoint"].items():
        extra = f" {cov['keys_found']}" if cov.get("keys_found") else ""
        print(f"{name:24s} {cov['status']:10s} {cov['meaning']}{extra}")
    print(f"{rep['requests_sent']} request(s); report {path} (no values, safe to share)")
    return 0


def cmd_audit_current(args) -> int:
    from notadegen.audit.current import audit_current
    from notadegen.timeutil import utc_now
    if args.competition == "CL":
        return _audit_current_cl(args)
    rep = audit_current(load_tables(args), _store(args), utc_now(), competition=args.competition)
    path = reports_dir(args) / "current_audit.json"
    path.write_text(json.dumps(rep, indent=1, default=_json_default), encoding="utf-8")
    if "error" in rep:
        sys.exit(rep["error"])
    print(json.dumps(rep["summary"], indent=1))
    for r in rep["result_conflicts"][:20]:
        print("RESULT_CONFLICT", r)
    # Explained differences (openfootball placeholder slots, DST) are counted in the summary;
    # only the unexplained ones are listed here. All are in the JSON report.
    odd = [r for r in rep["kickoff_differences"] if r["likely"] == "reschedule or data error"]
    for r in odd[:20]:
        print("KICKOFF_UNEXPLAINED", r)
    for name in ("only_football_data_org", "only_openfootball"):
        for r in rep["coverage"][name][:20]:
            print(name.upper(), r)
    print("TEMPORAL", "; ".join(rep["temporal_integrity"]))
    print(f"full report: {path} (safe to share: contains no credentials)")
    return 0


def _audit_current_cl(args) -> int:
    from notadegen.cl.live import audit_cl_current
    from notadegen.timeutil import utc_now
    try:
        rep = audit_cl_current(data_dir(args), _store(args), utc_now())
    except FileNotFoundError as exc:
        sys.exit(str(exc))
    path = reports_dir(args) / "current_audit_CL.json"
    path.write_text(json.dumps(rep, indent=1, default=_json_default), encoding="utf-8")
    if "error" in rep:
        sys.exit(rep["error"])
    print(json.dumps(rep["summary"], indent=1))
    print("BY_STAGE", rep["by_stage"])
    for name in rep["new_clubs"]:
        hint = rep["suggested_aliases"].get(name)
        print("NEW_CLUB", name, f"(possible alias of {hint!r}: review, add to "
              "config/team_aliases_football_data_org_cl.json if it is the same club)"
              if hint else "")
    for r in rep["decided_after_90"][:20]:
        print("DECIDED_AFTER_90", r)
    for m in rep["tie_issues"] + rep["history_overlap_issues"]:
        print("ISSUE", m)
    print("TEMPORAL", "; ".join(rep["temporal_integrity"]))
    print(f"full report: {path} (safe to share: contains no credentials)")
    return 0


def cmd_scheduled_run(args) -> int:
    from notadegen.scheduled import scheduled_run
    comps = tuple(c.strip().upper() for c in args.competitions.split(",") if c.strip())
    st = scheduled_run(data_dir(args), fetch=not args.no_fetch, competitions=comps)
    if st.get("skipped"):
        return 0
    return 0 if st["ok"] else 1


def cmd_public_run(args) -> int:
    from notadegen.ingest import football_data_org as fdo
    from notadegen.ledger import LedgerError
    from notadegen.public import public_run
    try:
        st = public_run(data_dir(args), Path(args.out), fetch=not args.no_fetch)
    except (fdo.CredentialsMissing, fdo.ApiError, fdo.SchemaError, LedgerError) as exc:
        sys.exit(f"nothing to publish from this run: {exc}")
    print(json.dumps(st, indent=1, default=_json_default))
    return 0


def cmd_prices_record(args) -> int:
    from notadegen import prices
    leagues = prices.leagues_from(args.leagues)
    try:
        prices.record(data_dir(args), prices.connect(), leagues, args.minutes,
                      log=lambda text: print(text, flush=True))
    except (prices.CredentialsMissing, prices.ApiError) as exc:
        sys.exit(str(exc))
    return 0


def cmd_prices_check(args) -> int:
    from notadegen import prices
    league = prices.leagues_from(args.leagues)[0]
    try:
        row = prices.capture(prices.connect(), prices.PriceStore(data_dir(args)), league)
    except (prices.CredentialsMissing, prices.ApiError) as exc:
        sys.exit(str(exc))
    print(f"{len(row['matches'])} upcoming matches; {row['credits_left']} credits left this month")
    for m in row["matches"][:3]:
        print(f"{m['home']} v {m['away']}, {m['kickoff']}: {', '.join(m['books']) or 'no prices'}")
        kalshi = m["books"].get(prices.VENUE, {}).get("back")
        if kalshi:
            h, d, a = (100 / x for x in kalshi)
            print(f"  Kalshi, cents to buy: home {h:.1f}, draw {d:.1f}, away {a:.1f}")
    return 0


def cmd_prices_report(args) -> int:
    from notadegen import paper_prices, prices
    from notadegen.timeutil import utc_now
    rows, damaged = prices.PriceStore(data_dir(args)).read()
    if damaged:
        print(f"skipped {damaged} damaged line(s)")
    print("\n".join(paper_prices.report_lines(paper_prices.summarize(rows, utc_now()))))
    return 0


def main(argv: list[str] | None = None) -> int:
    # Legacy consoles and redirected streams can have a restricted encoding.
    for stream in (sys.stdout, sys.stderr):
        if reconfigure := getattr(stream, "reconfigure", None):
            reconfigure(errors="backslashreplace")
    ap = argparse.ArgumentParser(prog="notadegen")
    ap.add_argument("--data-dir", default=None, help="default: $NOTADEGEN_DATA_DIR or ./data")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ingest")
    p.add_argument("--latest", action="store_true", help="use master instead of pinned commits")
    p.add_argument("--england-dir", help="local clone of openfootball/england (manual import)")
    p.add_argument("--json-dir", help="local clone of openfootball/football.json")
    p.add_argument("--first-season", type=int, default=2000, help="start year, e.g. 2000")
    p.add_argument("--last-season", type=int, default=2026, help="start year, e.g. 2026")
    p.set_defaults(func=cmd_ingest)
    sub.add_parser("verify").set_defaults(func=cmd_verify)
    sub.add_parser("coverage").set_defaults(func=cmd_coverage)
    sub.add_parser("tune").set_defaults(func=cmd_tune)
    p = sub.add_parser("freeze")
    p.add_argument("--tuning", default="data/reports/tuning_dev.json")
    p.set_defaults(func=cmd_freeze)
    p = sub.add_parser("evaluate")
    p.add_argument("--split", choices=["dev", "validation", "test", "holdout_2026"],
                   required=True)
    p.add_argument("--confirm-frozen", default=None)
    p.add_argument("--n-boot", type=int, default=1000)
    p.add_argument("--model-version", choices=["baseline_v1", "baseline_v2", "baseline_v2_1"],
                   default="baseline_v1")
    p.set_defaults(func=cmd_evaluate)
    p = sub.add_parser("report", help="re-summarise saved predictions without refitting")
    p.add_argument("--split", choices=["dev", "validation", "test", "holdout_2026"],
                   required=True)
    p.add_argument("--n-boot", type=int, default=1000)
    p.set_defaults(func=cmd_report)
    p = sub.add_parser("reconcile-football-data")
    p.add_argument("--dir", required=True)
    p.set_defaults(func=cmd_reconcile_fd)
    p = sub.add_parser("fetch-current")
    p.add_argument("--competition", default="PL")
    p.add_argument("--season", type=int, default=None, help="start year; default current")
    p.add_argument("--no-cache", action="store_true")
    p.add_argument("--from-file", default=None, help="import a saved API response instead")
    p.add_argument("--synthetic", action="store_true", help="mark --from-file data synthetic")
    p.set_defaults(func=cmd_fetch_current)
    p = sub.add_parser("current-status")
    p.add_argument("--competition", default="PL")
    p.set_defaults(func=cmd_current_status)
    p = sub.add_parser("import-research")
    p.add_argument("file")
    p.set_defaults(func=cmd_import_research)
    p = sub.add_parser("collect")
    p.add_argument("--competition", default="PL", choices=["PL", "CL"])
    p.set_defaults(func=cmd_collect)
    p = sub.add_parser("record-outcomes")
    p.add_argument("--competition", default="PL", choices=["PL", "CL"])
    p.set_defaults(func=cmd_record_outcomes)
    p = sub.add_parser("ledger")
    p.add_argument("--n-boot", type=int, default=500)
    p.set_defaults(func=cmd_ledger)
    p = sub.add_parser("availability-outlook",
                       help="upcoming fixtures: effect of reported absences (scenario only)")
    p.add_argument("--competition", default="PL", choices=["PL", "CL"])
    p.add_argument("--days", type=int, default=14)
    p.set_defaults(func=cmd_availability_outlook)
    p = sub.add_parser("availability-evaluate",
                       help="score the availability scenario on resolved ledger forecasts")
    p.add_argument("--n-boot", type=int, default=1000)
    p.set_defaults(func=cmd_availability_evaluate)
    p = sub.add_parser("apifootball-backfill",
                       help="cache API-Football injury lists and player stats (resumable)")
    p.add_argument("--budget", type=int, default=90, help="max requests this run")
    p.set_defaults(func=cmd_apifootball_backfill)
    sub.add_parser("tune-v2").set_defaults(func=cmd_tune_v2)
    p = sub.add_parser("cl-ingest", help="Champions League history (openfootball, CC0)")
    p.add_argument("--cl-dir", default=None, help="local clone of openfootball/champions-league")
    p.set_defaults(func=cmd_cl_ingest)
    p = sub.add_parser("cl-evaluate", help="Champions League walk-forward backtest")
    p.add_argument("--split", choices=["dev", "validation", "test"], required=True)
    p.add_argument("--confirm-frozen", default=None)
    p.add_argument("--n-boot", type=int, default=1000)
    p.add_argument("--model-version", choices=["cl_v1", "cl_v2"], default="cl_v1")
    p.set_defaults(func=cmd_cl_evaluate)
    p = sub.add_parser("cl-ingest-domestic",
                       help="domestic top flights for the CL v2 global Elo (openfootball, CC0)")
    p.add_argument("--domestic-dir", default=None, help="local clone of openfootball/football.json")
    p.add_argument("--latest", action="store_true",
                   help="use master instead of the pinned commit (current-season results)")
    p.set_defaults(func=cmd_cl_ingest_domestic)
    p = sub.add_parser("import-match-stats",
                       help="research-only stats/odds from hand-downloaded "
                            "football-data.co.uk CSVs")
    p.add_argument("--dir", required=True)
    p.add_argument("--allow-other-divisions", action="store_true")
    p.set_defaults(func=cmd_import_match_stats)
    p = sub.add_parser("probe-fields", help="which lineup/stat fields your API plan returns")
    p.add_argument("--competition", default="PL")
    p.set_defaults(func=cmd_probe_fields)
    p = sub.add_parser("audit-current", help="live data vs history: conflicts, identity, time")
    p.add_argument("--competition", default="PL")
    p.set_defaults(func=cmd_audit_current)
    p = sub.add_parser("scheduled-run", help="lock, fetch, collect, verify, back up, log")
    p.add_argument("--no-fetch", action="store_true", help="skip the football-data.org refresh")
    p.add_argument("--competitions", default="PL,CL",
                   help="comma-separated; CL is skipped when no CL history is loaded")
    p.set_defaults(func=cmd_scheduled_run)
    p = sub.add_parser("public-run", help="forecast and score into a public ledger folder "
                                          "(docs/public_ledger.md)")
    p.add_argument("--out", required=True, help="folder holding the published files")
    p.add_argument("--no-fetch", action="store_true", help="use the snapshots already held")
    p.set_defaults(func=cmd_public_run)
    for name, func, text in (
            ("prices-record", cmd_prices_record, "save Kalshi and bookmaker prices when due"),
            ("prices-check", cmd_prices_check, "save prices now (1 credit) and show Kalshi's"),
            ("prices-report", cmd_prices_report, "paper trades against the close (averages only)")):
        p = sub.add_parser(name, help=f"{text} (docs/prices.md)")
        if func is not cmd_prices_report:
            p.add_argument("--leagues", default=os.environ.get("NOTADEGEN_PRICE_LEAGUES"),
                           help="comma-separated The Odds API league keys (default soccer_epl)")
        if func is cmd_prices_record:
            p.add_argument("--minutes", type=float, default=0, help="keep going this long")
        p.set_defaults(func=func)
    from notadegen.combos_cli import add_parser as add_combos
    add_combos(sub)
    args = ap.parse_args(argv)
    # one data folder for every component (e.g. the CL v2 domestic file), resolved once
    os.environ["NOTADEGEN_DATA_DIR"] = str(data_dir(args).resolve())
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
