"""Public forecast ledger: one unattended cloud run and the public check of its record.

What is published (the ``ledger`` branch of the repository):

* ``forecasts.jsonl``  hash-chained forecasts and abstentions only, recorded before kickoff.
* ``scoreboard.json``  average scores of the resolved forecasts, against the league-average model.
* ``coverage.json``    for every fixture and lead-time window: forecast, abstained or missed.
* ``README.md``        the same for people.

Match results and raw provider responses are never published: results are read from the current
fetch, used to compute averages in a temporary copy, and dropped. See docs/public_ledger.md.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

from notadegen.evaluation.sequential import sequential_summary, verdict_lines
from notadegen.ingest import football_data_org as fdo
from notadegen.ledger import HORIZONS, Ledger, LedgerError
from notadegen.prospective import (
    Inputs,
    build_inputs,
    collect,
    load_model_sets,
    prospective_summary,
    record_outcomes,
    upcoming,
)
from notadegen.snapshots import SnapshotStore
from notadegen.timeutil import utc_now

LEDGER_FILE = "forecasts.jsonl"
PUBLISHED = (LEDGER_FILE, "scoreboard.json", "coverage.json", "README.md")
# A forecast is recorded, then published. Fixtures closer than this are left out, so that a slow
# upload cannot publish a forecast after kickoff.
PUBLISH_MARGIN = timedelta(minutes=10)
# Enough to test the main claim and the two trials. v2.1 scores almost the same as v1 and would
# nearly double the size of the public file; the PC ledger still collects it.
MODEL_VERSIONS = ("baseline_v1", "candidate_v3_draw", "candidate_v4_average")
REFERENCE = ("dixon_coles", "baseline_v1")
SCORES = ("logloss_1x2", "brier_1x2", "logloss_total", "logloss_btts")
ATTRIBUTION = "Football data provided by the Football-Data.org API"


def public_run(data_dir: Path, out_dir: Path, *, fetch: bool = True,
               now_fn: Callable[[], datetime] = utc_now,
               model_sets: dict[str, dict] | None = None) -> dict:
    """Fetch, forecast, score and write the public files. Raises if the fetch fails: nothing is
    recorded from stale or provisional inputs, and the gap shows up in the coverage."""
    from notadegen.store import DB_NAME, read_build

    data_dir, out_dir = Path(data_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tables, run = read_build(data_dir / DB_NAME)
    if run is None:
        raise LedgerError("no history: run `notadegen ingest` first")
    store = SnapshotStore(data_dir)
    if fetch:
        client = fdo.FootballDataOrgClient(fdo.load_api_key(), store)
        fdo.fetch_current(client, {t["team_id"] for t in tables["team"]}, competition="PL")
    inputs = build_inputs(tables, run, store, now_fn())
    if inputs.source != fdo.PROVIDER:
        raise LedgerError("no current football-data.org data: nothing was recorded")
    led = Ledger(out_dir / LEDGER_FILE, clock=now_fn)
    ok, message, _ = led.verify()
    if not ok:
        raise LedgerError(f"the published ledger failed verification: {message}")
    if model_sets is None:
        model_sets = {v: d for v, d in load_model_sets().items() if v in MODEL_VERSIONS}
    sets = model_sets
    todo = upcoming(inputs)
    todo = todo[todo["kickoff_utc"] > pd.Timestamp(inputs.as_of + PUBLISH_MARGIN)]
    summary = collect(led, inputs, sets, fixtures=todo.reset_index(drop=True))
    cover = coverage(led, inputs, sets)
    board = scoreboard(led, inputs)
    _write_json(out_dir / "coverage.json", cover)
    _write_json(out_dir / "scoreboard.json", board)
    (out_dir / "README.md").write_text(readme(led, cover, board, inputs), encoding="utf-8",
                                       newline="\n")
    ok, message, head = led.verify()
    if not ok:
        raise LedgerError(f"ledger failed verification after the run: {message}")
    return {**summary, "head": head, "records": len(led.records()),
            "input_errors": inputs.errors, "missed": cover["totals"]["missed"]}


def _write_json(path: Path, obj: dict) -> None:
    path.write_text(json.dumps(obj, indent=1, sort_keys=True, allow_nan=False) + "\n",
                    encoding="utf-8", newline="\n")


# --- coverage -------------------------------------------------------------------------------------
def coverage(ledger: Ledger, inputs: Inputs, model_sets: dict[str, dict]) -> dict:
    """What happened in every lead-time window that opened since the ledger started and has now
    closed. ``forecast`` needs every model; ``partial`` means some models abstained. A model
    added later counts only in windows that opened after its first record."""
    empty = {"forecast": 0, "partial": 0, "abstained": 0, "missed": 0}
    out = {"started_at_utc": None, "totals": dict(empty), "by_horizon": {}, "windows": []}
    records = [r for r in ledger.records() if r["kind"] == "forecast"]
    if not records:
        return out
    started = min(pd.Timestamp(r["recorded_at_utc"]) for r in records)
    out["started_at_utc"] = started.isoformat()
    expected = {(c.get("label", c["model"]), v) for v, doc in model_sets.items()
                for c in doc["models"]}
    first: dict[tuple, pd.Timestamp] = {}
    for r in records:
        key, at = (r["model"], r["model_version"]), pd.Timestamp(r["recorded_at_utc"])
        first[key] = min(at, first.get(key, at))
    held: dict[tuple, dict] = {}
    for r in records:
        slot = held.setdefault((r["fixture_id"], pd.Timestamp(r["kickoff_utc"]), r["horizon"]),
                               {"made": set(), "reasons": set()})
        if r["abstained"]:
            slot["reasons"].update(r["abstain_reasons"])
        else:
            slot["made"].add((r["model"], r["model_version"]))
    now = pd.Timestamp(inputs.as_of)
    f = inputs.frame
    f = f[(f["season"] == f["season"].max()) & f["kickoff_utc"].notna()
          & ~f["status"].isin(["postponed", "cancelled", "suspended"])]
    closes = [h for _, h in HORIZONS[1:]] + [0.0]
    for row in f.sort_values(["kickoff_utc", "fixture_id"]).itertuples():
        for (name, opens), shuts in zip(HORIZONS, closes, strict=True):
            begin = row.kickoff_utc - pd.Timedelta(hours=opens)
            end = row.kickoff_utc - pd.Timedelta(hours=shuts)
            if begin < started or end > now:
                continue
            slot = held.get((row.fixture_id, row.kickoff_utc, name))
            if slot is None:
                state = "missed"
            elif not slot["made"]:
                state = "abstained"
            else:
                due = {m for m in expected if m not in first or first[m] <= begin}
                state = "forecast" if due <= slot["made"] else "partial"
            out["totals"][state] += 1
            out["by_horizon"].setdefault(name, dict(empty))[state] += 1
            if state != "forecast":
                out["windows"].append({
                    "home": row.home, "away": row.away,
                    "kickoff_utc": row.kickoff_utc.isoformat(), "horizon": name,
                    "closed_at_utc": end.isoformat(), "state": state,
                    "reasons": sorted(slot["reasons"]) if slot else
                    ["no run recorded a forecast in this window"]})
    return out


# --- scores ---------------------------------------------------------------------------------------
def scoreboard(ledger: Ledger, inputs: Inputs, *, n_boot: int = 500) -> dict:
    """Averages only. Results enter a temporary copy of the ledger and are not kept."""
    if not ledger.path.exists():
        return {"cohorts": []}
    with tempfile.TemporaryDirectory() as tmp:
        copy = Ledger(Path(tmp) / LEDGER_FILE, clock=ledger.clock)
        shutil.copyfile(ledger.path, copy.path)
        record_outcomes(copy, inputs)
        summary = prospective_summary(copy, n_boot=n_boot)
        try:
            sequential = sequential_summary(copy, inputs.frame, inputs.as_of)
        except Exception as exc:  # noqa: BLE001  an extra: no fault in it may stop the forecasts
            print(f"verdict not updated: {exc}")
            sequential = None
    cohorts = []
    for c in summary["by_cohort"]:
        weeks = c["n_fixtures"] and _weeks(ledger, c)
        models = {}
        for name, m in c["models"].items():
            models[name] = {}
            for k in SCORES:
                diff = next((v for key, v in m[k].items() if key.startswith("diff_vs_")), None)
                models[name][k] = {"mean": round(m[k]["mean"], 4)}
                if diff:
                    models[name][k]["minus_baseline"] = round(diff["mean"], 4)
                    if weeks >= 8:  # too few weeks give a misleadingly narrow interval
                        models[name][k]["ci95"] = [round(x, 4) for x in diff["ci95"]]
        cohorts.append({"horizon": c["horizon"], "policy": c["policy"],
                        "code_fingerprint": c["code_fingerprint"],
                        "matches": c["n_fixtures"], "models": models})
    return {"cohorts": cohorts, "sequential": sequential}


def _weeks(ledger: Ledger, cohort: dict) -> int:
    f = ledger.forecasts()
    f = f[(f["horizon"] == cohort["horizon"]) & (f["policy"] == cohort["policy"])
          & (f["code_fingerprint"] == cohort["code_fingerprint"])]
    f = f[f["kickoff_utc"] < pd.Timestamp(ledger.clock())]
    iso = f["kickoff_utc"].dt.isocalendar()
    return len(set(zip(iso["year"], iso["week"], strict=True)))


# --- page -----------------------------------------------------------------------------------------
def readme(ledger: Ledger, cover: dict, board: dict, inputs: Inputs) -> str:
    now = pd.Timestamp(inputs.as_of)
    latest: dict[str, dict] = {}
    for r in ledger.records():
        if r["kind"] == "forecast" and not r["abstained"] \
                and (r["model"], r["model_version"]) == REFERENCE \
                and pd.Timestamp(r["kickoff_utc"]) > now:
            latest[r["fixture_id"]] = r
    lines = ["# NotADegen public forecast record", "",
             "Premier League forecasts recorded before kickoff by an unattended job, and scored "
             "afterwards. Paper-only research: no bets, no betting advice.", "",
             "## Upcoming matches", ""]
    if latest:
        lines += ["Dixon-Coles v1, latest forecast for each match.", "",
                  "| Kickoff (UTC) | Match | Home | Draw | Away |",
                  "| --- | --- | --- | --- | --- |"]
        for r in sorted(latest.values(), key=lambda r: (r["kickoff_utc"], r["home"])):
            p = r["markets"]
            lines.append(f"| {pd.Timestamp(r['kickoff_utc']):%d %b %Y %H:%M} | {r['home']} v "
                         f"{r['away']} | {p['p_home']:.0%} | {p['p_draw']:.0%} | "
                         f"{p['p_away']:.0%} |")
    else:
        lines.append("No match is inside the 72-hour forecast window.")
    lines += ["", "## Scores so far", ""]
    scored = [c for c in board["cohorts"] if c["models"]]
    if scored:
        lines += ["Log loss on home/draw/away; lower is better. The difference is against the "
                  "league-average model. Groups with different code versions are kept apart. "
                  "Fewer than 100 matches is too few to rank models.", "",
                  "| Window | Code | Matches | Model | Log loss | Difference [95% interval] |",
                  "| --- | --- | --- | --- | --- | --- |"]
        for c in scored:
            for name, m in sorted(c["models"].items()):
                s = m["logloss_1x2"]
                diff = f"{s['minus_baseline']:+.3f}" if "minus_baseline" in s else "baseline"
                if "ci95" in s:
                    diff += f" [{s['ci95'][0]:+.3f}, {s['ci95'][1]:+.3f}]"
                lines.append(f"| {c['horizon']} | {c['code_fingerprint'][:8]} | {c['matches']} | "
                             f"{name} | {s['mean']:.3f} | {diff} |")
    else:
        lines.append("No forecast match has finished yet.")
    lines += verdict_lines(board.get("sequential"))
    lines += ["", "## Coverage", "",
              "Every match has three windows: 72 to 24 hours, 24 to 3 hours, and the last 3 hours "
              "before kickoff. Missed windows are never filled in later.", ""]
    if cover["by_horizon"]:
        lines += ["| Window | Forecast | Some models abstained | All abstained | Missed |",
                  "| --- | --- | --- | --- | --- |"]
        for name, _ in HORIZONS:
            if c := cover["by_horizon"].get(name):
                lines.append(f"| {name} | {c['forecast']} | {c['partial']} | {c['abstained']} | "
                             f"{c['missed']} |")
    else:
        lines.append("No window has closed since the record started.")
    lines += ["", "## Check it yourself", "",
              "`forecasts.jsonl` is append-only and hash-chained. Each update is a commit that "
              "GitHub signed and dated. From a clone of the main branch, this checks the chain "
              "and that every forecast was published before its kickoff:", "",
              "```bash", "uv run python scripts/public_ledger.py verify", "```", "",
              "The method is in `docs/public_ledger.md` on the main branch.", "",
              f"{ATTRIBUTION}. Historical results: openfootball (CC0).", ""]
    return "\n".join(lines)


# --- public check ---------------------------------------------------------------------------------
def check_publication(records: list[dict], line_commit: list[str],
                      commit_time: dict[str, datetime | None]) -> list[str]:
    """Problems with when each record was published. ``line_commit`` names the commit that added
    each line, ``commit_time`` the time GitHub verified that commit's signature."""
    if len(records) != len(line_commit):
        return [f"{len(records)} records but {len(line_commit)} published lines"]
    problems = []
    for r, sha in zip(records, line_commit, strict=True):
        label = f"record {r['seq']} ({r.get('home')} v {r.get('away')}, {r.get('model')})"
        if r["kind"] != "forecast":
            problems.append(f"{label}: unexpected kind {r['kind']}")
            continue
        at = commit_time.get(sha)
        if at is None:
            problems.append(f"{label}: commit {sha[:10]} is not signed by GitHub")
        elif not at < datetime.fromisoformat(r["kickoff_utc"]).astimezone(UTC):
            problems.append(f"{label}: published {at:%Y-%m-%d %H:%M} UTC, at or after kickoff")
    return problems
