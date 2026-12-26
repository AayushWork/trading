import numpy as np
import pandas as pd
import pytest

from src.backtest.rotation_backtest import rotation_backtest
from src.execution.paper_broker import PaperBroker
from src.execution.runner import AutonomousTradingAgent
from src.screener.screener import StockScreener
from src.strategies.momentum_rotation import (
    LOOKBACK,
    SKIP,
    build_panels,
    momentum_scores,
    plan_rotation,
    select_targets,
)

N_DAYS = 600
DATES = pd.bdate_range("2021-01-01", periods=N_DAYS)


def make_df(daily_return, start=100.0, volume=1_000_000, n=N_DAYS):
    px = start * (1 + daily_return) ** np.arange(n)
    return pd.DataFrame(
        {"open": px, "high": px, "low": px, "close": px, "volume": float(volume)}, index=DATES[:n]
    )


def make_feed():
    # distinct constant daily growth rates -> momentum rank is known in advance
    rates = {"A": 0.0030, "B": 0.0020, "C": 0.0010, "D": 0.0000, "E": -0.0010}
    return {s: make_df(r) for s, r in rates.items()}


# ------------------------------------------------------------------ scores
def test_momentum_scores_use_skip_and_lookback_without_lookahead():
    close = pd.DataFrame({"X": np.arange(1.0, 401.0)})
    scores = momentum_scores(close)
    t = 300
    assert scores["X"].iloc[t] == pytest.approx(close["X"].iloc[t - SKIP] / close["X"].iloc[t - LOOKBACK] - 1)
    assert scores["X"].iloc[:LOOKBACK].isna().all()
    # changing future prices must not change today's score
    changed = close.copy()
    changed.loc[t + 1:, "X"] = 1e9
    assert momentum_scores(changed)["X"].iloc[t] == scores["X"].iloc[t]


# ------------------------------------------------------------------ select_targets
def test_select_targets_ranks_best_first_and_limits_to_top_n():
    close, _, value = build_panels(make_feed())
    out = select_targets(close, value, N_DAYS - 1, top_n=3)
    assert list(out.index) == ["A", "B", "C"]
    assert out.is_monotonic_decreasing


def test_select_targets_drops_illiquid_stocks():
    feed = make_feed()
    feed["A"] = make_df(0.0030, volume=1)  # turnover far below the floor
    close, _, value = build_panels(feed)
    assert "A" not in select_targets(close, value, N_DAYS - 1, top_n=5).index


def test_select_targets_respects_members():
    close, _, value = build_panels(make_feed())
    out = select_targets(close, value, N_DAYS - 1, top_n=5, members={"B", "C"})
    assert list(out.index) == ["B", "C"]


def test_select_targets_skips_stock_without_price_today_and_short_history():
    feed = make_feed()
    feed["A"] = feed["A"].iloc[:-1]  # no bar on the last date
    feed["F"] = make_df(0.01, n=N_DAYS).iloc[-100:]  # too short for a 12-1 window
    close, _, value = build_panels(feed)
    out = select_targets(close, value, N_DAYS - 1, top_n=10)
    assert "A" not in out.index and "F" not in out.index


# ------------------------------------------------------------------ plan_rotation
def test_plan_sells_dropped_keeps_retained_and_buys_missing():
    plan = plan_rotation(
        targets=["A", "B"],
        holdings={"A": 10, "Z": 5},
        prices={"A": 100.0, "B": 50.0, "Z": 200.0},
        cash=1000.0,
        top_n=2,
    )
    assert plan["sells"] == [("Z", 5)]
    assert plan["equity"] == pytest.approx(1000 + 1000 + 1000)
    assert plan["slot_value"] == pytest.approx(1500.0)
    assert plan["buys"] == [("B", 30, 50.0)]  # 1500 // 50
    assert plan["skipped"] == []


def test_plan_buys_limited_by_free_cash_and_skips_unaffordable_or_missing_price():
    plan = plan_rotation(
        targets=["A", "B", "C", "D"],
        holdings={},
        prices={"A": 100.0, "B": 400.0, "C": float("nan")},
        cash=1000.0,
        top_n=2,  # slot = 500
    )
    assert plan["buys"] == [("A", 5, 100.0), ("B", 1, 400.0)]  # 500 + 400 spent, 100 left
    assert dict(plan["skipped"]) == {"C": "no price", "D": "no price"}


def test_plan_skips_stock_priced_above_slot():
    plan = plan_rotation(["A"], {}, {"A": 5000.0}, cash=1000.0, top_n=2)
    assert plan["buys"] == [] and plan["skipped"][0][0] == "A"


# ------------------------------------------------------------------ backtest
def test_backtest_picks_known_winners_and_equity_is_consistent():
    feed = make_feed()
    res = rotation_backtest(feed, DATES[LOOKBACK + 30], top_n=2, capital=100000.0, cost_per_side=0.0)
    assert res["cagr_pct"] > 0
    assert res["open_positions"] == 2
    eq = res["equity_curve"]
    assert eq.iloc[0] == pytest.approx(100000.0, rel=0.02)
    assert eq.index.is_monotonic_increasing
    # holding the two fastest growers must beat holding the slowest
    slow = rotation_backtest({"E": feed["E"], "D": feed["D"]}, DATES[LOOKBACK + 30], top_n=2, cost_per_side=0.0)
    assert res["cagr_pct"] > slow["cagr_pct"]


def test_backtest_fills_at_next_open_not_signal_close():
    feed = make_feed()
    base = rotation_backtest(feed, DATES[LOOKBACK + 30], top_n=2, cost_per_side=0.0)
    cheap_open = {}
    for s, d in feed.items():
        d = d.copy()
        d["open"] = d["close"] * 0.5  # buying at the open is half the price, so more shares are bought
        cheap_open[s] = d
    assert rotation_backtest(cheap_open, DATES[LOOKBACK + 30], top_n=2, cost_per_side=0.0)["cagr_pct"] > base["cagr_pct"]


def test_backtest_costs_reduce_return():
    feed = make_feed()
    free = rotation_backtest(feed, DATES[LOOKBACK + 30], top_n=2, cost_per_side=0.0)
    paid = rotation_backtest(feed, DATES[LOOKBACK + 30], top_n=2, cost_per_side=0.01)
    assert paid["cagr_pct"] < free["cagr_pct"]
    assert paid["costs_paid"] > 0 and free["costs_paid"] == 0


def test_backtest_membership_filter_excludes_non_members():
    feed = make_feed()
    membership = pd.DataFrame(
        {
            "symbol": ["C", "D"],
            "valid_from": [pd.Timestamp("2000-01-01")] * 2,
            "valid_to": [pd.NaT, pd.NaT],
        }
    )
    res = rotation_backtest(feed, DATES[LOOKBACK + 30], top_n=2, membership=membership, cost_per_side=0.0)
    full = rotation_backtest(feed, DATES[LOOKBACK + 30], top_n=2, cost_per_side=0.0)
    assert res["cagr_pct"] < full["cagr_pct"]  # restricted to C and D, not A and B


def test_backtest_without_a_full_momentum_window_stays_in_cash_and_short_range_returns_empty():
    res = rotation_backtest({"A": make_df(0.001, n=50)}, DATES[0], top_n=2)
    assert res["trades"] == 0 and res["cagr_pct"] == 0
    assert rotation_backtest({"A": make_df(0.001)}, DATES[-5], top_n=2) == {}


# ------------------------------------------------------------------ paper broker trailing flag
def test_paper_broker_without_trailing_never_sets_a_stop():
    broker = PaperBroker(initial_capital=100000.0, slippage_pct=0.0)
    broker.place_buy_order("TCS", 10, 100.0, 0.0, trailing_enabled=False)
    broker.update_market_price("TCS", 130.0)
    assert broker.positions["TCS"].stop_loss == 0.0
    broker.update_market_price("TCS", 50.0)
    assert "TCS" in broker.positions  # no stop to hit


# ------------------------------------------------------------------ agent
def make_agent(mode="paper"):
    return AutonomousTradingAgent(api_key="k", api_secret="s", mode=mode, initial_capital=100000.0, max_positions=3)


class StubData:
    def __init__(self, feed):
        self.feed = feed

    def get_multi_decade_batch(self, symbols, start, end):
        return {s: self.feed[s] for s in symbols if s in self.feed}


def test_plan_and_execute_rotation_on_paper(monkeypatch):
    agent = make_agent()
    agent.data_mgr = StubData(make_feed())
    agent.log_activity = lambda *a, **k: None
    plan = agent.plan_momentum_rotation(symbols=list("ABCDE"), top_n=2)
    assert [s for s, _, _ in plan["buys"]] == ["A", "B"]
    assert plan["sells"] == []

    done = agent.execute_momentum_rotation(plan)
    assert {d["symbol"] for d in done} == {"A", "B"}
    assert all(not p.trailing_enabled for p in agent.paper_broker.positions.values())

    # a big rise must not create a stop on a rotation position
    agent.paper_broker.update_market_price("A", agent.paper_broker.positions["A"].entry_price * 1.5)
    assert agent.paper_broker.positions["A"].stop_loss == 0.0

    # next month the ranking changes: only B and C allowed -> A sold, C bought
    agent.data_mgr = StubData({k: v for k, v in make_feed().items() if k in "BCDE"})
    plan2 = agent.plan_momentum_rotation(symbols=list("BCDE"), top_n=2)
    assert [s for s, _ in plan2["sells"]] == ["A"]
    assert [s for s, _, _ in plan2["buys"]] == ["C"]
    agent.execute_momentum_rotation(plan2)
    assert set(agent.paper_broker.positions) == {"B", "C"}


def test_plan_uses_nifty_500_by_default_and_raises_without_data(monkeypatch):
    agent = make_agent()
    agent.log_activity = lambda *a, **k: None
    monkeypatch.setattr(StockScreener, "get_nifty_500_symbols", staticmethod(lambda: ["A"]))
    agent.data_mgr = StubData({})
    with pytest.raises(RuntimeError):
        agent.plan_momentum_rotation()


def test_execute_rotation_refuses_live_mode():
    agent = make_agent("live")
    with pytest.raises(RuntimeError):
        agent.execute_momentum_rotation({"sells": [], "buys": [], "prices": {}})


# ------------------------------------------------------------------ suggest_top_n
def test_suggest_top_n_prefers_largest_workable_n_and_falls_back_when_budget_is_small():
    from src.strategies.momentum_rotation import suggest_top_n

    ranked = [f"S{i}" for i in range(20)]
    cheap = {s: 100.0 for s in ranked}
    n, rows = suggest_top_n(ranked, cheap, 1_000_000)
    assert n == 20 and len(rows) == 16 and rows[0]["skipped"] == 0

    mid = {s: 3000.0 for s in ranked}
    n, rows = suggest_top_n(ranked, mid, 100_000)
    by_n = {r["n"]: r for r in rows}
    assert by_n[20]["deployed_pct"] == pytest.approx(60.0)  # 5,000 per slot buys one 3,000 share
    assert n == 16 and by_n[16]["deployed_pct"] >= 90  # 6,250 per slot buys two shares = 96% invested

    expensive = {s: 50_000.0 for s in ranked}  # nothing is affordable at any N: falls back to the best of a bad lot
    n, rows = suggest_top_n(ranked, expensive, 100_000)
    assert all(r["buys"] == 0 for r in rows) and n == 20


# ------------------------------------------------------------------ budget, rotation-only holdings, live execution
from src.execution.rotation_book import load_book, save_book  # noqa: E402
from tests.fakes import FakeKite, RecordingNotifier  # noqa: E402


def make_live_agent(tmp_path, kite, book=None):
    agent = make_agent("live")
    agent.order_mgr.notifier = RecordingNotifier()
    agent.kite_client = kite
    agent.order_mgr.kite = kite
    agent.auth_mgr.is_authenticated = lambda: True
    agent.rotation_book_path = tmp_path / "book.json"
    agent.log_activity = lambda *a, **k: None
    agent.data_mgr = StubData(make_feed())
    if book is not None:
        save_book({"positions": book, "last_executed": None}, agent.rotation_book_path)
    return agent


def kite_holding(symbol, qty, last):
    return {"tradingsymbol": symbol, "quantity": qty, "t1_quantity": 0, "average_price": last, "last_price": last}


def test_budget_caps_the_cash_the_plan_may_spend():
    agent = make_agent()
    agent.log_activity = lambda *a, **k: None
    agent.data_mgr = StubData(make_feed())
    scan = agent.scan_momentum_universe(list("ABCDE"))
    plan = agent.build_rotation_plan(scan, top_n=2, budget=20000.0)
    assert plan["equity"] == pytest.approx(20000.0)
    assert sum(q * px for _, q, px in plan["buys"]) <= 20000.0


def test_paper_rotation_ignores_positions_it_did_not_open():
    agent = make_agent()
    agent.log_activity = lambda *a, **k: None
    agent.paper_broker.place_buy_order("Z", 10, 100.0, 90.0)  # a normal trailing position from another strategy
    agent.data_mgr = StubData(make_feed())
    plan = agent.build_rotation_plan(agent.scan_momentum_universe(list("ABCDE")), top_n=2)
    assert plan["sells"] == [] and "Z" not in plan["holdings"]


def test_live_rotation_only_touches_its_own_positions_and_places_no_gtt(tmp_path):
    kite = FakeKite(holdings=[kite_holding("Z", 5, 200.0), kite_holding("X", 10, 100.0)], cash=100000.0)
    agent = make_live_agent(tmp_path, kite, book={"X": 10, "Y": 3})  # Y is in the book but no longer in Kite
    scan = agent.scan_momentum_universe(list("ABCDE"))
    plan = agent.build_rotation_plan(scan, top_n=2, budget=50000.0)
    assert plan["holdings"] == {"X": 10}  # Z was never bought by the rotation, Y is gone from Kite
    assert plan["sells"] == [("X", 10)]
    assert plan["cash"] == pytest.approx(49000.0)  # 99% of Kite cash, capped by budget minus holdings

    done = agent.execute_momentum_rotation(plan, confirm_live=True)
    sides = [(o["tradingsymbol"], o["transaction_type"]) for o in kite.orders]
    assert sides[0] == ("X", "SELL") and {s for s in sides[1:]} == {("A", "BUY"), ("B", "BUY")}
    assert all(o["tradingsymbol"] != "Z" for o in kite.orders)
    assert kite.placed_gtts == []
    assert len(done) == 3
    book = load_book(agent.rotation_book_path)
    assert set(book["positions"]) == {"A", "B"}  # X sold, stale Y dropped, Z never recorded
    assert book["last_executed"]


def test_live_rotation_failed_orders_are_not_recorded(tmp_path):
    kite = FakeKite(holdings=[kite_holding("X", 10, 100.0)])
    kite.fail_place_order = True
    agent = make_live_agent(tmp_path, kite, book={"X": 10})
    plan = agent.build_rotation_plan(agent.scan_momentum_universe(list("ABCDE")), top_n=2)
    assert agent.execute_momentum_rotation(plan, confirm_live=True) == []
    assert load_book(agent.rotation_book_path)["positions"] == {"X": 10}


def test_live_rotation_requires_confirmation_and_a_session(tmp_path):
    agent = make_live_agent(tmp_path, FakeKite())
    with pytest.raises(RuntimeError):
        agent.execute_momentum_rotation({"sells": [], "buys": [], "prices": {}})
    agent.auth_mgr.is_authenticated = lambda: False
    with pytest.raises(RuntimeError):
        agent.rotation_snapshot()
