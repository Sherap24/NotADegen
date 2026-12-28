"""Public forecast ledger: one unattended cloud run and the public check of its record.

What is published (the ``ledger`` branch of the repository):

* ``forecasts.jsonl``  hash-chained forecasts and abstentions only, recorded before kickoff.
* ``scoreboard.json``  average scores of the resolved forecasts, against the league-average model.
* ``coverage.json``    for every fixture and lead-time window: forecast, abstained or missed.
* ``upcoming.json``    the latest reference forecast for each match still to come, with its reasons.
* ``past.json``        the last forecast for every match that has kicked off, right or wrong.
* ``forecasts.csv``    every forecast by every model in one table, with the time it was recorded.
* ``season.jsonl``     one line a day: simulated title, top-four and relegation chances.
* ``fixtures.json``    once a day: expected goals and clean-sheet chances in the coming matches.
* ``importance.json``  once a day: how much each of the next matches decides.
* ``news_agent.jsonl`` the news agent trial, hash-chained in the same way (docs/news_agent.md).
* ``README.md``        the same for people.

Raw provider responses are never published. Results are read from the current fetch, used to compute
averages in a temporary copy, and dropped, unless ``record.SHOW_RESULTS`` is on: then the final
scores of forecast matches are published too. See docs/public_ledger.md.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

from notadegen.evaluation.protocol import code_fingerprint
from notadegen.evaluation.sequential import sequential_summary, verdict_lines
from notadegen.fpl import fixture_ratings
from notadegen.importance import OUTCOMES, importance, ranked
from notadegen.ingest import football_data_org as fdo
from notadegen.ledger import HORIZONS, Ledger, LedgerError
from notadegen.matches import available_before
from notadegen.models import build_model
from notadegen.models.base import ScoreModel
from notadegen.news_agent import INBOX_FILE, KIND, NEWS_FILE
from notadegen.news_agent import readme_lines as news_lines
from notadegen.news_agent import record as record_news
from notadegen.news_agent import summary as news_summary
from notadegen.prospective import (
    Inputs,
    build_inputs,
    collect,
    load_model_sets,
    prospective_summary,
    record_outcomes,
    upcoming,
)
from notadegen.record import describe, forecast_table, past_matches
from notadegen.season import N_SIMS, STRENGTH_SD, league_table, simulate
from notadegen.snapshots import SnapshotStore
from notadegen.timeutil import utc_now

LEDGER_FILE = "forecasts.jsonl"
SEASON_FILE = "season.jsonl"
FIXTURES_FILE = "fixtures.json"
IMPORTANCE_FILE = "importance.json"
PAST_FILE = "past.json"
TABLE_FILE = "forecasts.csv"
APPEND_ONLY = (LEDGER_FILE, SEASON_FILE, NEWS_FILE)
PUBLISHED = (LEDGER_FILE, SEASON_FILE, "scoreboard.json", "coverage.json", "upcoming.json",
             FIXTURES_FILE, IMPORTANCE_FILE, NEWS_FILE, PAST_FILE, TABLE_FILE, "README.md")
# A forecast is recorded, then published. Fixtures closer than this are left out, so that a slow
# upload cannot publish a forecast after kickoff.
PUBLISH_MARGIN = timedelta(minutes=10)
# Enough to test the main claim and the two trials. v2.1 scores almost the same as v1 and would
# nearly double the size of the public file; the PC ledger still collects it.
MODEL_VERSIONS = ("baseline_v1", "candidate_v3_draw", "candidate_v4_average")
REFERENCE = ("dixon_coles", "baseline_v1")
IMPORTANCE_DAYS = 10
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
    try:
        news = record_news(out_dir / NEWS_FILE, out_dir / INBOX_FILE, led.records(), now_fn())
    except Exception as exc:  # noqa: BLE001  an extra: no fault in it may stop the forecasts
        news = f"not updated: {exc}"
    cover = coverage(led, inputs, sets)
    board = scoreboard(led, inputs, news=out_dir / NEWS_FILE)
    _write_json(out_dir / "coverage.json", cover)
    _write_json(out_dir / "scoreboard.json", board)
    _write_json(out_dir / "upcoming.json", {"model": "@".join(REFERENCE),
                                            "matches": upcoming_matches(led, inputs)})
    try:
        records = led.records()
        _write_json(out_dir / PAST_FILE, {"model": "@".join(REFERENCE),
                                          "matches": past_matches(records, inputs, REFERENCE)})
        (out_dir / TABLE_FILE).write_text(forecast_table(records, inputs), encoding="utf-8",
                                          newline="\n")
        record = "updated"
    except Exception as exc:  # noqa: BLE001  an extra: no fault in it may stop the forecasts
        record = f"not updated: {exc}"
    # The match forecasts are the record that matters, so a season problem never blocks them. The
    # reason is printed, and the watch job reports a day without season chances.
    try:
        season = season_line(out_dir / SEASON_FILE, inputs)
    except (ValueError, FloatingPointError) as exc:
        season = f"not updated: {exc}"
    try:
        fixtures = fixtures_file(out_dir / FIXTURES_FILE, inputs)
    except Exception as exc:  # noqa: BLE001  an extra: no fault in it may stop the forecasts
        fixtures = f"not updated: {exc}"
    try:
        decides = importance_file(out_dir / IMPORTANCE_FILE, inputs)
    except Exception as exc:  # noqa: BLE001  an extra: no fault in it may stop the forecasts
        decides = f"not updated: {exc}"
    (out_dir / "README.md").write_text(readme(led, cover, board, inputs), encoding="utf-8",
                                       newline="\n")
    ok, message, head = led.verify()
    if not ok:
        raise LedgerError(f"ledger failed verification after the run: {message}")
    return {**summary, "head": head, "records": len(led.records()),
            "input_errors": inputs.errors, "missed": cover["totals"]["missed"],
            "season": season, "fixtures": fixtures, "importance": decides,
            "record": record, "news": news}


def _write_json(path: Path, obj: dict) -> None:
    path.write_text(json.dumps(obj, indent=1, sort_keys=True, allow_nan=False) + "\n",
                    encoding="utf-8", newline="\n")


def fixtures_file(path: Path, inputs: Inputs) -> str:
    """Once a day, replace the fixture ratings the FPL picks page reads. After a failure the last
    good file stays, with its own date."""
    day = inputs.as_of.date().isoformat()
    if path.exists() and json.loads(path.read_text(encoding="utf-8")).get("day", "") >= day:
        return "already made today"
    cfg = next(c for c in load_model_sets()[REFERENCE[1]]["models"] if c["model"] == REFERENCE[0])
    _write_json(path, {"day": day, "made_at_utc": inputs.as_of.isoformat(),
                       "model": "@".join(REFERENCE), "matches": fixture_ratings(inputs, cfg)})
    return "updated"


# --- season chances -------------------------------------------------------------------------------
def season_line(path: Path, inputs: Inputs, *, n_sims: int = N_SIMS) -> str:
    """Append today's season chances once every result so far is settled. Past days never change."""
    day = inputs.as_of.date().isoformat()
    held = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    if held and json.loads(held[-1])["day"] >= day:
        return "already made today"
    model, rows, done, left, changes = _season_state(inputs)
    f = simulate(model, done, left, adjustments=changes, n_sims=n_sims)
    names = dict(zip(rows["home_team_id"], rows["home"], strict=True))
    clubs = [{"club": names[t], "title": round(float(f.champion[i]), 4),
              "top_four": round(float(f.top_four[i]), 4),
              "relegated": round(float(f.relegated[i]), 4),
              "points": [int(f.points_range[i, 0]), round(float(f.mean_points[i]), 1),
                         int(f.points_range[i, 1])]} for i, t in enumerate(f.team_ids)]
    line = {"day": day, "made_at_utc": pd.Timestamp(inputs.as_of).isoformat(),
            "season": rows["season"].iloc[0],
            "model": "@".join(REFERENCE), "strength_sd": STRENGTH_SD, "n_sims": n_sims,
            "code": _code_hash("season.py"), "matches_left": len(left),
            "points_changes": {names[t]: v for t, v in sorted(changes.items())},
            "clubs": sorted(clubs, key=lambda c: (-c["points"][1], c["club"]))}
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(line, sort_keys=True, allow_nan=False) + "\n")
    return "updated"


def _season_state(inputs: Inputs) -> tuple[ScoreModel, pd.DataFrame, pd.DataFrame, pd.DataFrame,
                                           dict[str, int]]:
    """Fitted model, this season's matches (all, played, left) and points deductions. Raises while
    a match is being played or settled."""
    if inputs.errors:
        raise ValueError("; ".join(inputs.errors))
    now = pd.Timestamp(inputs.as_of)
    rows = inputs.frame[inputs.frame["season"] == inputs.frame["season"].max()]
    train = available_before(inputs.frame, now)
    done = rows[rows["fixture_id"].isin(train["fixture_id"])]
    left = rows[~rows["fixture_id"].isin(train["fixture_id"])]
    open_now = left["fthg"].notna() | ((left["kickoff_utc"] <= now)
                                       & ~left["status"].isin(["postponed", "cancelled",
                                                               "suspended"]))
    if open_now.any():
        raise ValueError(f"{int(open_now.sum())} matches are being played or settled")
    cfg = next(c for c in load_model_sets()[REFERENCE[1]]["models"] if c["model"] == REFERENCE[0])
    model = build_model(cfg).fit(train, now)
    return model, rows, done, left, points_changes(done, inputs.standings)


def _code_hash(*files: str) -> str:
    code = hashlib.sha256(code_fingerprint().encode())
    for name in files:
        code.update((Path(__file__).parent / name).read_bytes().replace(b"\r\n", b"\n"))
    return code.hexdigest()[:16]


def importance_file(path: Path, inputs: Inputs, *, n_sims: int = N_SIMS) -> str:
    """Once a day, replace the list of how much each match of the next days decides
    (docs/match_importance.md). After a failure the last good file stays, with its own date."""
    day = inputs.as_of.date().isoformat()
    if path.exists() and json.loads(path.read_text(encoding="utf-8")).get("day", "") >= day:
        return "already made today"
    model, rows, done, left, changes = _season_state(inputs)
    now = pd.Timestamp(inputs.as_of)
    due = left["kickoff_utc"].where(~left["status"].isin(["postponed", "cancelled", "suspended"]))
    due = due.where(due > now)
    # After a long break, take the first round that comes.
    end = max(now + pd.Timedelta(days=IMPORTANCE_DAYS), due.min() + pd.Timedelta(days=3))
    ids, found = importance(model, done, left, (due <= end).to_numpy().nonzero()[0].tolist(),
                            adjustments=changes, n_sims=n_sims)
    names = dict(zip(rows["home_team_id"], rows["home"], strict=True))

    def club(m, i: int) -> dict:  # chances now, and with each result seen from this club's side
        win, draw, loss = m.chances[i] if i == m.home else m.chances[i][::-1]
        table = {"now": m.now[i], "win": win, "draw": draw, "loss": loss}
        return {"club": names[ids[i]], **{o: {k: round(float(v[c]), 3) for k, v in table.items()}
                                          for c, o in enumerate(OUTCOMES)}}

    _write_json(path, {
        "day": day, "made_at_utc": now.isoformat(), "season": rows["season"].iloc[0],
        "model": "@".join(REFERENCE), "strength_sd": STRENGTH_SD, "n_sims": n_sims,
        "code": _code_hash("season.py", "importance.py"),
        "matches": [{"rank": place, "kickoff_utc": left["kickoff_utc"].iloc[m.fixture].isoformat(),
                     "decides": round(m.decides, 3), "standard_error": round(m.standard_error, 4),
                     **{f"decides_{o}": round(float(v), 3)
                        for o, v in zip(OUTCOMES, m.decides_each, strict=True)},
                     "home": club(m, m.home), "away": club(m, m.away)}
                    for place, m in ranked(found)]})
    return "updated"


def points_changes(done: pd.DataFrame, standings: pd.DataFrame | None) -> dict[str, int]:
    """Points deducted by the league: the provider's table minus the points from results. Any other
    difference means the two disagree, and no season chances are made."""
    if standings is None or not (total := standings[standings["type"] == "TOTAL"]).size:
        raise ValueError("no league table to check for points deductions")
    teams = sorted(total["team_id"])
    clubs = set(done["home_team_id"]) | set(done["away_team_id"])
    if not clubs <= set(teams):
        raise ValueError("the league table and the results name different clubs")
    ours = league_table(done, teams)
    games = pd.concat([done["home_team_id"], done["away_team_id"]]).value_counts()
    out = {}
    for r in total.itertuples():
        points, diff, goals = ours[teams.index(r.team_id)]
        if (r.played, r.goal_difference, r.goals_for) != (games.get(r.team_id, 0), diff, goals):
            raise ValueError("the league table does not match the results yet")
        if r.points > points:
            raise ValueError("the league table shows more points than the results give")
        if r.points < points:
            out[r.team_id] = int(r.points - points)
    return out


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
def scoreboard(ledger: Ledger, inputs: Inputs, *, n_boot: int = 500,
               news: Path | None = None) -> dict:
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
        try:
            agent = news_summary(news, copy, inputs.frame, inputs.as_of) if news else None
        except Exception as exc:  # noqa: BLE001  an extra: no fault in it may stop the forecasts
            print(f"news agent not scored: {exc}")
            agent = None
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
    out = {"cohorts": cohorts, "sequential": sequential}
    return {**out, "news_agent": agent} if agent else out


def _weeks(ledger: Ledger, cohort: dict) -> int:
    f = ledger.forecasts()
    f = f[(f["horizon"] == cohort["horizon"]) & (f["policy"] == cohort["policy"])
          & (f["code_fingerprint"] == cohort["code_fingerprint"])]
    f = f[f["kickoff_utc"] < pd.Timestamp(ledger.clock())]
    iso = f["kickoff_utc"].dt.isocalendar()
    return len(set(zip(iso["year"], iso["week"], strict=True)))


# --- page -----------------------------------------------------------------------------------------
def latest_forecasts(ledger: Ledger, inputs: Inputs) -> list[dict]:
    """The newest reference forecast for each match that has not kicked off."""
    now = pd.Timestamp(inputs.as_of)
    latest: dict[str, dict] = {}
    for r in ledger.records():
        if r["kind"] == "forecast" and not r["abstained"] \
                and (r["model"], r["model_version"]) == REFERENCE \
                and pd.Timestamp(r["kickoff_utc"]) > now:
            latest[r["fixture_id"]] = r
    return sorted(latest.values(), key=lambda r: (r["kickoff_utc"], r["home"]))


def upcoming_matches(ledger: Ledger, inputs: Inputs) -> list[dict]:
    """The latest forecast for each match to come, with every earlier one for the same kickoff."""
    records = [r for r in ledger.records() if r["kind"] == "forecast" and not r["abstained"]]
    return [describe([r for r in records if (r["fixture_id"], r["kickoff_utc"])
                      == (last["fixture_id"], last["kickoff_utc"])], REFERENCE)
            for last in latest_forecasts(ledger, inputs)]


def readme(ledger: Ledger, cover: dict, board: dict, inputs: Inputs) -> str:
    latest = latest_forecasts(ledger, inputs)
    lines = ["# NotADegen public forecast record", "",
             "Premier League forecasts recorded before kickoff by an unattended job, and scored "
             "afterwards. Paper-only research: no bets, no betting advice.", "",
             "## Upcoming matches", ""]
    if latest:
        lines += ["Dixon-Coles v1, latest forecast for each match.", "",
                  "| Kickoff (UTC) | Match | Home | Draw | Away |",
                  "| --- | --- | --- | --- | --- |"]
        for r in latest:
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
    lines += news_lines(board.get("news_agent"))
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
    lines += ["", "## Season chances", "",
              "`season.jsonl` holds one line a day with each club's simulated title, top-four and "
              "relegation chances. The method and its past accuracy are in "
              "`docs/season_simulator.md` on the main branch. `importance.json` ranks the next "
              "matches by how often their result alone changes the champion, the top four or the "
              "relegated clubs (`docs/match_importance.md`).", "",
              "`fixtures.json` rates each club's coming matches for the FPL picks page "
              "(`docs/fpl_picks.md`).", "",
              "## Every forecast", "",
              "`forecasts.csv` opens in any spreadsheet. It has every forecast by every model, the "
              "time each was recorded and the hash of its line in `forecasts.jsonl`. `past.json` "
              "has the last forecast for each match that has kicked off. None is ever removed.", "",
              "## Check it yourself", "",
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
        if r["kind"] not in ("forecast", KIND):
            problems.append(f"{label}: unexpected kind {r['kind']}")
            continue
        at = commit_time.get(sha)
        if at is None:
            problems.append(f"{label}: commit {sha[:10]} is not signed by GitHub")
        elif not at < datetime.fromisoformat(r["kickoff_utc"]).astimezone(UTC):
            problems.append(f"{label}: published {at:%Y-%m-%d %H:%M} UTC, at or after kickoff")
    return problems
