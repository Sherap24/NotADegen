"""Command line: ``uv run notadegen <command>``.

ingest      fetch pinned openfootball files (or import local clones), build and store tables
verify      rebuild from the stored raw snapshots and compare hashes with the last ingest
coverage    print season coverage, reconciliation and freshness
tune        dev-split grid search (writes data/reports/tuning_dev.json)
freeze      write config/models.json from the tuning results (best dev log loss per model)
evaluate    walk-forward evaluation of the frozen config on a split
reconcile-football-data   compare personally downloaded football-data.co.uk CSVs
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
    results = json.loads(Path(args.tuning).read_text())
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

    cfg = load_config()
    guard_test(cfg)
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
                    "code_fingerprint": code_fingerprint(), "data_content_hash": data_hash,
                    "availability_policy": RETRO_V1.name, "horizon": "T-24h",
                    "label": "retrospective backtest on data downloaded after the fact",
                    "generated_at_utc": datetime.now(UTC).isoformat(timespec="seconds")})
    body = json.dumps(summary, indent=1, default=_json_default, sort_keys=True)
    if args.split == "test":
        log_test_run(cfg, hashlib.sha256(body.encode()).hexdigest()[:16],
                     data_content_hash=data_hash, policy=RETRO_V1.name)
    summary["test_set_status"] = test_status(config_hash(cfg["models"]))
    out = reports_dir(args) / f"eval_{args.split}.json"
    out.write_text(json.dumps(summary, indent=1, default=_json_default), encoding="utf-8")
    preds.to_csv(reports_dir(args) / f"predictions_{args.split}.csv", index=False)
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


def main(argv: list[str] | None = None) -> int:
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
    p.set_defaults(func=cmd_evaluate)
    p = sub.add_parser("report", help="re-summarise saved predictions without refitting")
    p.add_argument("--split", choices=["dev", "validation", "test", "holdout_2026"],
                   required=True)
    p.add_argument("--n-boot", type=int, default=1000)
    p.set_defaults(func=cmd_report)
    p = sub.add_parser("reconcile-football-data")
    p.add_argument("--dir", required=True)
    p.set_defaults(func=cmd_reconcile_fd)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
