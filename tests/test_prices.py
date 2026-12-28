"""Private price recorder and paper trades (made-up prices; no network)."""

import json
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from notadegen import paper_prices as pp
from notadegen import prices
from notadegen.ingest.football_data_org import ApiError, Response, load_api_key

KICKOFF = datetime(2030, 11, 30, 15, 0, tzinfo=UTC)
KEY = "made-up-key-for-tests"


def iso(t):
    return t.isoformat().replace("+00:00", "Z")


def event(kickoff=KICKOFF, now=KICKOFF, match_id="m1", kalshi=(0.5, 0.27, 0.26),
          sharp=(0.5, 0.25, 0.25), books=prices.SHARP_BOOKS):
    def book(key, probs):
        outcomes = [{"name": n, "price": 1 / p}
                    for n, p in zip(("Away FC", "Home FC", "Draw"),
                                    (probs[2], probs[0], probs[1]), strict=True)]
        return {"key": key, "last_update": iso(now),
                "markets": [{"key": "h2h", "last_update": iso(now), "outcomes": outcomes}]}
    return {"id": match_id, "commence_time": iso(kickoff), "home_team": "Home FC",
            "away_team": "Away FC",
            "bookmakers": [book(b, sharp) for b in books] + [book("kalshi", kalshi)]}


class Clock:
    def __init__(self, start):
        self.t = start

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += timedelta(seconds=seconds)


class Service:
    """Stands in for The Odds API."""

    def __init__(self, clock, kickoffs=(KICKOFF,), left=400, fail=()):
        self.clock, self.kickoffs, self.left, self.fail = clock, kickoffs, left, list(fail)
        self.paid = []

    def __call__(self, url, headers, timeout):
        assert f"apiKey={KEY}" in url
        events = [event(k, self.clock.t, f"m{i}") for i, k in enumerate(self.kickoffs)]
        if "/odds?" in url:
            assert "kalshi" in url and "pinnacle" in url and "markets=h2h&" in url
            self.paid.append(self.clock.t)
            if self.fail:
                return Response(self.fail.pop(0), {}, f"refused {KEY}".encode())
            self.left -= 1
        head = {"x-requests-remaining": str(self.left)}
        return Response(200, head, json.dumps(events).encode())


def run(tmp_path, clock, service, minutes, log=lambda _: None):
    return prices.record(tmp_path, prices.OddsApi(KEY, service), minutes=minutes,
                         now_fn=clock.now, sleep=clock.sleep, log=log)


def snapshot(lead, **kw):
    now = KICKOFF - lead
    return {"league": "soccer_epl", "retrieved": now.isoformat(), "credits_left": 1,
            "matches": [prices.tidy_match(event(now=now, **kw))]}


DAY, THREE, LINEUPS, CLOSE = (timedelta(hours=23), timedelta(hours=2.5), timedelta(minutes=50),
                              timedelta(minutes=3))


def test_each_window_is_recorded_once_and_before_kickoff(tmp_path):
    clock = Clock(KICKOFF - timedelta(hours=26))
    service = Service(clock)
    for _ in range(27):  # hourly runs of 58 minutes, as the scheduled task does
        start = clock.t
        run(tmp_path, clock, service, 58)
        clock.t = start + timedelta(hours=1)
    rows, damaged = prices.PriceStore(tmp_path).read()
    leads = [KICKOFF - prices.parse_time(r["retrieved"]) for r in rows]
    assert [prices.window_of(x) for x in leads] == ["day", "three_hours", "lineups", "close"]
    assert damaged == 0 and len(service.paid) == 4 and min(leads) > timedelta(0)


def test_matches_with_the_same_kickoff_share_one_request(tmp_path):
    clock = Clock(KICKOFF - DAY)
    service = Service(clock, kickoffs=(KICKOFF, KICKOFF, KICKOFF + timedelta(minutes=30)))
    assert run(tmp_path, clock, service, 58) == 1
    assert len(prices.PriceStore(tmp_path).read()[0][0]["matches"]) == 3


def test_failed_request_is_retried_and_the_key_never_shows(tmp_path):
    clock, said = Clock(KICKOFF - DAY), []
    service = Service(clock, fail=[500, 429])
    assert run(tmp_path, clock, service, 10, said.append) == 1
    waits = np.diff([t.timestamp() for t in service.paid])
    assert waits[0] >= 60 and waits[1] >= 120
    assert any("500" in s for s in said) and KEY not in " ".join(said)


def test_a_refused_key_stops_the_run(tmp_path):
    clock = Clock(KICKOFF - DAY)
    with pytest.raises(prices.KeyRejected) as exc:
        run(tmp_path, clock, Service(clock, fail=[401]), 58)
    assert KEY not in str(exc.value)
    assert run(tmp_path, clock, Service(clock), 0) == 1  # the lock was released


def test_credits_are_kept_in_reserve(tmp_path):
    clock = Clock(KICKOFF - DAY)
    service = Service(clock, left=prices.CREDIT_RESERVE)
    assert run(tmp_path, clock, service, 5) == 0 and service.paid == []


def test_only_one_recorder_runs(tmp_path):
    clock = Clock(KICKOFF - DAY)
    store = prices.PriceStore(tmp_path)
    lock = prices.FileLock.try_acquire(store.folder / "record.lock")
    try:
        assert run(tmp_path, clock, Service(clock), 0) == 0
    finally:
        lock.release()


def test_unexpected_answer_is_an_api_error():
    api = prices.OddsApi(KEY, lambda *_: Response(200, {}, b'[{"id": "x"}]'))
    with pytest.raises(ApiError):
        api.prices("soccer_epl")


def test_store_survives_a_cut_short_line(tmp_path):
    store = prices.PriceStore(tmp_path)
    store.append({"a": 1})
    with open(store.path, "ab") as f:
        f.write(b'{"a": 2, "b"')
    store.append({"a": 3})
    rows, damaged = store.read()
    assert [r["a"] for r in rows] == [1, 3] and damaged == 1


def test_key_is_read_from_dotenv_by_name(tmp_path):
    env = tmp_path / ".env"
    env.write_text(f"FOOTBALL_DATA_ORG_API_KEY=other\nTHE_ODDS_API_KEY='{KEY}'\n")
    assert load_api_key({}, env, prices.ENV_KEY) == KEY
    assert load_api_key({}, env) == "other"


def test_margin_is_removed():
    p = pp.remove_margin([1.9, 3.5, 4.0])
    assert p.sum() == pytest.approx(1) and p[0] > p[1] > p[2]
    assert pp.remove_margin([2, 4, 4]) == pytest.approx([0.5, 0.25, 0.25])


def test_fair_price_needs_two_fresh_books_and_ignores_kalshi():
    now = KICKOFF - DAY
    m = prices.tidy_match(event(now=now, kalshi=(0.9, 0.05, 0.05)))
    assert pp.fair_price(m, now) == pytest.approx([0.5, 0.25, 0.25])
    assert pp.fair_price(m, now + timedelta(minutes=31)) is None
    one = prices.tidy_match(event(now=now, books=("pinnacle",)))
    assert pp.fair_price(one, now) is None


def test_taker_needs_the_gap_after_the_fee():
    # fee at 0.47 is 1.74 cents, so 0.47 costs 0.4874: 1.26 points under a fair 0.50
    hit = pp.by_match([snapshot(DAY, kalshi=(0.47, 0.27, 0.27))])["m1"]["windows"]
    assert pp.taker_entry(hit) == (0, pytest.approx(0.47 + 0.07 * 0.47 * 0.53))
    miss = pp.by_match([snapshot(DAY, kalshi=(0.48, 0.27, 0.27))])["m1"]["windows"]
    assert pp.taker_entry(miss) is None


def test_taker_never_buys_at_the_close():
    snaps = [snapshot(DAY), snapshot(CLOSE, kalshi=(0.3, 0.27, 0.27))]
    assert [t["kind"] for t in pp.paper_trades(snaps)] == ["maker"]


def test_maker_fills_only_when_a_later_price_reaches_the_bid():
    # fair 0.50 a day ahead: the bid is 0.49, and draw and away bids are 0.24
    assert pp.paper_trades([snapshot(DAY), snapshot(CLOSE)]) == []
    snaps = [snapshot(DAY), snapshot(THREE, kalshi=(0.49, 0.27, 0.27)),
             snapshot(CLOSE, sharp=(0.46, 0.27, 0.27))]
    trades = [t for t in pp.paper_trades(snaps) if t["kind"] == "maker"]
    paid = 0.49 + 0.0175 * 0.49 * 0.51
    assert [t["value"] for t in trades] == [pytest.approx(0.46 / paid - 1)]


def test_trade_without_a_close_is_counted_but_not_scored():
    s = pp.summarize([snapshot(DAY, kalshi=(0.4, 0.3, 0.3))], KICKOFF + timedelta(hours=3))
    taker = s["kinds"]["taker"]
    assert (taker["trades"], taker["no_close"], taker["scored"]) == (1, 1, 0)


def test_moved_kickoff_drops_prices_from_the_old_one():
    later = KICKOFF + timedelta(days=30)
    snaps = [snapshot(DAY, kalshi=(0.4, 0.3, 0.3)),
             {"league": "soccer_epl", "retrieved": (later - CLOSE).isoformat(), "credits_left": 1,
              "matches": [prices.tidy_match(event(later, later - CLOSE))]}]
    assert pp.paper_trades(snaps) == []


def many(n, close):
    out = []
    for i in range(n):
        kickoff = KICKOFF + timedelta(days=2 * i)
        for lead, kw in ((LINEUPS, {"kalshi": (0.45, 0.3, 0.3)}), (CLOSE, {"sharp": close(i)})):
            now = kickoff - lead
            out.append({"league": "soccer_epl", "retrieved": now.isoformat(), "credits_left": 1,
                        "matches": [prices.tidy_match(event(kickoff, now, f"m{i:03d}", **kw))]})
    return out


def test_verdict_waits_for_150_and_ignores_later_matches():
    end = KICKOFF + timedelta(days=1000)
    good, bad = (0.5, 0.25, 0.25), (0.3, 0.35, 0.35)
    early = pp.summarize(many(149, lambda i: good), end)["kinds"]["taker"]
    assert early["verdict"] == "too early" and "mean" not in early
    done = pp.summarize(many(200, lambda i: good if i < 150 else bad), end)["kinds"]["taker"]
    assert done["verdict"] == "continue" and done["mean"] == pytest.approx(
        0.5 / (0.45 + 0.07 * 0.45 * 0.55) - 1)
    assert pp.summarize(many(150, lambda i: bad), end)["kinds"]["taker"]["verdict"] == "drop"


def test_report_has_averages_but_no_teams(tmp_path, capsys, monkeypatch):
    from notadegen.cli import main
    monkeypatch.setenv("NOTADEGEN_DATA_DIR", str(tmp_path))
    store = prices.PriceStore(tmp_path)
    past = datetime(2026, 1, 3, 15, 0, tzinfo=UTC)
    for lead in (DAY, CLOSE):
        store.append({"league": "soccer_epl", "retrieved": (past - lead).isoformat(),
                      "credits_left": 1, "matches": [prices.tidy_match(event(past, past - lead))]})
    assert main(["--data-dir", str(tmp_path), "prices-report"]) == 0
    text = capsys.readouterr().out
    assert "0 of 150 scored" in text and "Home FC" not in text
