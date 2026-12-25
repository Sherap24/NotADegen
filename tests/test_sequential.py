"""Sequential verdict: the interval, the fixed order and what gets published (invented data)."""

import json
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from scipy.optimize import minimize_scalar

from notadegen.evaluation import sequential as sq
from notadegen.evaluation.walkforward import prediction_rows
from notadegen.ledger import Ledger, fold_matrix
from notadegen.prospective import Inputs
from notadegen.public import coverage, readme, scoreboard

DC_NAIVE = sq.PRIMARY[0]
T0 = pd.Timestamp("2030-08-10 15:00", tz="UTC")


# --- the interval ---------------------------------------------------------------------------------
def test_choices_are_the_registered_ones():
    """Fixed on 2026-12-24 before any scored match. Changing one needs a new, dated registration."""
    assert (sq.DECLARED, sq.HORIZON, sq.SCORE) == ("2026-12-24", "T-24h", "logloss_1x2")
    assert (sq.FAMILY_ALPHA, sq.ALPHA, sq.MIN_MATCHES, sq.STEP) == (0.05, 0.025, 100, 10)
    assert [(c.model, c.reference, c.v_opt) for c in sq.PRIMARY] == [
        (("dixon_coles", "baseline_v1"), ("naive", "baseline_v1"), 110.0),
        (("average", "candidate_v4_average"), ("dixon_coles", "baseline_v1"), 2.4)]


def test_boundary_matches_published_formula_and_reference_values():
    # Reference values from the authors' packages (comparecast 1.0.0 / confseq 0.0.11, both MIT),
    # which tune for v = 30 with a close approximation to the best rho.
    a = 0.025
    rho = 30 / (2 * np.log(1 / a) + np.log(1 + 2 * np.log(1 / a)))
    assert sq.boundary([30.0, 100.0], a, rho) == pytest.approx([17.96099535, 33.47748838])


def test_rho_gives_the_tightest_boundary_at_v_opt():
    best = minimize_scalar(lambda r: float(sq.boundary(30.0, 0.025, r)), bounds=(0.01, 30),
                           method="bounded", options={"xatol": 1e-8}).x
    assert sq.mixture_rho(30.0, 0.025) == pytest.approx(best, rel=1e-3)


def test_differences_are_exact_and_never_clipped():
    p, q = np.array([[0.5, 0.3, 0.2]]), np.array([[0.4, 0.3, 0.3]])
    assert sq.possible_differences(p, q)[0] == pytest.approx(
        [np.log(0.4 / 0.5), 0, np.log(0.3 / 0.2)])
    with pytest.raises(ValueError, match="above zero"):
        sq.possible_differences(np.array([[1.0, 0.0, 0.0]]), q)


def test_mean_and_width_by_hand():
    mean, half = sq.confidence_sequence([0.2, -0.4], [1.0, 2.0], alpha=0.05, v_opt=1.0)
    rho = sq.mixture_rho(1.0, 0.05)
    assert mean == pytest.approx([0.2, -0.1])
    assert half == pytest.approx([sq.boundary(0.25, 0.05, rho), sq.boundary(1.25, 0.05, rho) / 2])


def test_false_alarms_stay_below_alpha_where_repeated_ordinary_intervals_do_not():
    rng = np.random.default_rng(20261224)
    reps, n = 1500, 400
    p = rng.dirichlet([8, 5, 6], size=(reps, n))
    q = rng.dirichlet([40, 25, 30], size=(reps, n))
    d = sq.possible_differences(p, q)
    # Truth between the two forecasts, where neither has an edge on any match.
    at_p, at_q = (p * d).sum(-1), (q * d).sum(-1)
    r = p + (-at_p / (at_q - at_p))[..., None] * (q - p)
    assert np.abs((r * d).sum(-1)).max() < 1e-12
    y = (rng.random((reps, n, 1)) > np.cumsum(r, -1)[..., :2]).sum(-1)
    x = np.take_along_axis(d, y[..., None], -1)[..., 0]
    width = np.ptp(d, axis=-1)
    mean, half = sq.confidence_sequence(x, width, alpha=0.05, v_opt=float((width**2).mean()) * 95)
    assert (np.abs(mean) > half).any(axis=1).mean() <= 0.05  # looks after every match
    t = np.arange(1, n + 1)
    sd = np.sqrt(np.cumsum(x**2, 1) / t - mean**2)
    weekly = np.abs(mean)[:, 79::10] > (1.96 * sd / np.sqrt(t))[:, 79::10]
    assert weekly.any(axis=1).mean() > 0.12


# --- order and selection --------------------------------------------------------------------------
def pair_table(n):
    return pd.DataFrame({
        "fixture_id": [f"f{i:03d}" for i in range(n)],
        "kickoff_utc": [T0 + pd.Timedelta(days=i // 2) for i in range(n)],  # two at a time
        "p_home": 0.5, "p_draw": 0.3, "p_away": 0.2,
        "p_home_ref": 0.4, "p_draw_ref": 0.3, "p_away_ref": 0.3})


def results(pairs, skip=()):
    return {f: {"fthg": i % 3, "ftag": 1, "kickoff_utc": k.isoformat()}
            for i, (f, k) in enumerate(zip(pairs["fixture_id"], pairs["kickoff_utc"], strict=True))
            if f not in skip}


def schedule(pairs, **status):
    f = pairs[["fixture_id", "kickoff_utc"]].copy()
    f["status"] = [status.get(x, "played") for x in f["fixture_id"]]
    return f


LATER = T0 + pd.Timedelta(days=99)


def test_late_result_holds_up_later_matches_and_never_reorders():
    pairs = pair_table(10)
    before = sq.finished_in_order(pairs, results(pairs, skip=["f004"]),
                                  schedule(pairs, f004="in_play"), LATER)
    assert list(before["fixture_id"]) == ["f000", "f001", "f002", "f003"]
    after = sq.finished_in_order(pairs, results(pairs), schedule(pairs), LATER)
    assert list(after["fixture_id"]) == list(pairs["fixture_id"])
    pd.testing.assert_frame_equal(after.iloc[:4], before)


def test_called_off_and_moved_matches_are_dropped_and_future_ones_wait():
    pairs = pair_table(8)
    frame = schedule(pairs, f002="postponed")
    frame.loc[frame["fixture_id"] == "f003", "kickoff_utc"] += pd.Timedelta(days=40)
    got = sq.finished_in_order(pairs, results(pairs, skip=["f002", "f003"]), frame,
                               pairs["kickoff_utc"].iloc[6])
    assert list(got["fixture_id"]) == ["f000", "f001", "f004", "f005"]
    # A fixture that vanishes from the feed is unexplained, so it holds the sequence.
    got = sq.finished_in_order(pairs, results(pairs, skip=["f001"]),
                               frame[frame["fixture_id"] != "f001"], LATER)
    assert list(got["fixture_id"]) == ["f000"]


def forecast_rows():
    base = {"competition": "PL", "horizon": "T-24h", "abstained": False, "fixture_id": "f1",
            "kickoff_utc": T0, "forecast_time_utc": T0 - pd.Timedelta(hours=20),
            "recorded_at_utc": T0 - pd.Timedelta(hours=20), "model": "dixon_coles",
            "model_version": "baseline_v1", "p_home": 0.5, "p_draw": 0.3, "p_away": 0.2}
    return base, {**base, "model": "naive"}


@pytest.mark.parametrize("change", [
    {"horizon": "T-3h"}, {"abstained": True}, {"competition": "CL"}, {"p_draw": 0.0},
    {"model_version": "other"}, {"recorded_at_utc": T0},
    {"forecast_time_utc": T0 - pd.Timedelta(hours=10)}])
def test_a_match_counts_only_with_both_primary_forecasts_from_one_run(change):
    a, b = forecast_rows()
    assert len(sq.eligible(pd.DataFrame([a, b]), DC_NAIVE)) == 1
    assert len(sq.eligible(pd.DataFrame([{**a, **change}, b]), DC_NAIVE)) == 0


def test_code_versions_are_pooled_and_ties_have_a_fixed_order():
    a, b = forecast_rows()
    rows = [{**r, "fixture_id": f, "code_fingerprint": fp}
            for f, fp in (("f2", "new"), ("f1", "old")) for r in (a, b)]
    assert list(sq.eligible(pd.DataFrame(rows), DC_NAIVE)["fixture_id"]) == ["f1", "f2"]


# --- what is published ----------------------------------------------------------------------------
def finished(n, home_goals=2):
    return pair_table(n).assign(fthg=home_goals, ftag=1)


def test_nothing_shown_before_the_minimum_and_no_change_between_steps():
    few = sq.compare(finished(99), DC_NAIVE)
    assert few["verdict"] == sq.EARLY and "mean" not in few and "interval" not in few
    at_100 = sq.compare(finished(100), DC_NAIVE)
    odd = finished(109)
    odd.loc[100:, "fthg"] = 0  # nine very different results since the last update
    assert {**sq.compare(odd, DC_NAIVE), "matches": 100} == at_100


def test_only_the_rounded_mean_depends_on_results():
    allowed = {"comparison", "model", "reference", "matches", "matches_used", "mean", "interval",
               "verdict"}
    home, away = sq.compare(finished(120), DC_NAIVE), sq.compare(finished(120, 0), DC_NAIVE)
    assert set(home) == allowed
    assert home["mean"] != away["mean"] and home["mean"] == round(home["mean"], 3)
    widths = [np.subtract(*r["interval"][::-1]) for r in (home, away)]
    assert widths[0] == pytest.approx(widths[1], abs=0.0011)


def test_verdict_words():
    assert [sq.verdict(*x) for x in ((-0.2, -0.1), (0.1, 0.2), (-0.1, 0.1), (-0.1, 0.0))] == [
        "ahead", "behind", "too early to say", "too early to say"]
    assert sq.compare(finished(400), DC_NAIVE)["verdict"] == "ahead"
    assert sq.compare(finished(400, 0), DC_NAIVE)["verdict"] == "behind"


def grid(home, away):
    g = np.outer(*(np.exp(-m) * m ** np.arange(12) / np.array(
        [float(np.prod(np.arange(1, k + 1))) for k in range(12)]) for m in (home, away)))
    return g / g.sum()


def test_public_page_and_scoreboard(tmp_path):
    clock = [T0.to_pydatetime()]
    led = Ledger(tmp_path / "forecasts.jsonl", clock=lambda: clock[0])
    grids = {("naive", "baseline_v1"): grid(1.5, 1.2),
             ("dixon_coles", "baseline_v1"): grid(2.4, 0.7),
             ("average", "candidate_v4_average"): grid(2.3, 0.7)}
    n, rows = 104, []
    for i in range(n):
        kickoff = T0 + pd.Timedelta(days=i)
        clock[0] = (kickoff - pd.Timedelta(hours=20)).to_pydatetime()
        rows.append({"fixture_id": f"f{i:03d}", "season": "2030/31", "home": f"H{i}",
                     "away": f"A{i}", "kickoff_utc": kickoff, "status": "played", "fthg": 2.0,
                     "ftag": 0.0, "result_available_utc": kickoff + pd.Timedelta(hours=3)})
        for (model, version), g in grids.items():
            pr = prediction_rows(model, pd.DataFrame(rows[-1:]).drop(columns="fthg"), g[None])
            assert led.add_forecast({
                **{k: rows[-1][k] for k in ("fixture_id", "season", "home", "away",
                                            "kickoff_utc")},
                "competition": "PL", "forecast_time_utc": clock[0], "horizon": "T-24h",
                "model": model, "model_version": version, "config_hash": "x",
                "code_fingerprint": "f" * 16, "policy": "p", "warnings": [], "abstained": False,
                "abstain_reasons": [], "is_synthetic": False,
                "data": {"data_snapshot_id": "s", "snapshots": [
                    {"snapshot_id": "s", "observed_at_utc": "2030-01-01T00:00:00+00:00"}]},
                "markets": {k: float(pr.iloc[0][k]) for k in pr if k.startswith(("p_", "exp_"))},
                "score_matrix": fold_matrix(g)})
    clock[0] = (kickoff + pd.Timedelta(days=1)).to_pydatetime()
    inputs = Inputs(pd.DataFrame(rows), clock[0], "test", [
        {"snapshot_id": "s", "observed_at_utc": (kickoff + pd.Timedelta(hours=5)).isoformat()}])
    before = led.path.read_bytes()
    board = scoreboard(led, inputs, n_boot=20)
    first, second = board["sequential"]["comparisons"]
    assert (first["matches"], first["matches_used"], first["verdict"]) == (n, 100, "ahead")
    assert second["matches_used"] == 100
    text = json.dumps(board, allow_nan=False)
    assert "fthg" not in text and "f000" not in text and led.path.read_bytes() == before
    page = readme(led, coverage(led, inputs, {}), board, inputs)
    section = page.split("## Verdict so far")[1].split("## Coverage")[0]
    assert "**ahead**" in section and "| 100 |" in section and "2026-12-24" in section
    assert "## Scores so far" in page


def test_empty_ledger(tmp_path):
    led = Ledger(tmp_path / "forecasts.jsonl")
    frame = pd.DataFrame(columns=["fixture_id", "kickoff_utc", "status"])
    now = datetime.now(UTC) - timedelta(hours=1)
    s = sq.sequential_summary(led, frame, now)
    assert [c["verdict"] for c in s["comparisons"]] == [sq.EARLY] * 2
    page = "\n".join(sq.verdict_lines(s))
    assert page.count("too early to say") >= 2 and "shown from 100 matches" in page
    inputs = Inputs(frame, now, "test", [])
    board = scoreboard(led, inputs)
    assert board == {"cohorts": []} and sq.verdict_lines(board.get("sequential")) == []


def test_a_fault_in_the_verdict_never_stops_the_forecasts(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from notadegen import public
    ledger = tmp_path / "forecasts.jsonl"
    ledger.write_text("", encoding="utf-8")

    def broken(*args):
        raise RuntimeError("boom")

    monkeypatch.setattr(public, "sequential_summary", broken)
    monkeypatch.setattr(public, "record_outcomes", lambda *args: 0)
    monkeypatch.setattr(public, "prospective_summary", lambda *args, **kw: {"by_cohort": []})
    board = public.scoreboard(SimpleNamespace(path=ledger, clock=None),
                              SimpleNamespace(frame=None, as_of=None))
    assert board == {"cohorts": [], "sequential": None}
    assert public.verdict_lines(board["sequential"]) == []
