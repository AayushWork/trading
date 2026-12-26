from datetime import datetime

import pandas as pd
import pytest

from src.execution.runner import AutonomousTradingAgent
from src.strategies.base import SignalType, TradeSignal
from tests.fakes import FakeKite, RecordingNotifier, active_gtt


def make_agent(mode="paper", kite=None, capital=100000.0, max_positions=3):
    agent = AutonomousTradingAgent(api_key="k", api_secret="s", mode=mode, initial_capital=capital, max_positions=max_positions)
    agent.order_mgr.notifier = RecordingNotifier()
    if kite is not None:
        agent.kite_client = kite
        agent.order_mgr.kite = kite
    return agent


def holding(symbol, qty, avg, last, t1=0):
    return {"tradingsymbol": symbol, "quantity": qty, "t1_quantity": t1, "average_price": avg, "last_price": last}


# ------------------------------------------------------------------ square-off
def test_live_square_off_sells_every_holding_and_cancels_gtts():
    kite = FakeKite(
        holdings=[holding("TCS", 5, 3000, 3100), holding("INFY", 3, 1500, 1450, t1=2)],
        gtts=[active_gtt("TCS", 2800.0, 1), active_gtt("INFY", 1400.0, 2)],
    )
    agent = make_agent("live", kite)
    assert agent.emergency_square_off_all() == 2
    sold = {o["tradingsymbol"]: o["quantity"] for o in kite.orders}
    assert sold == {"TCS": 5, "INFY": 5}
    assert sorted(kite.deleted_gtts) == [1, 2]


def test_live_square_off_counts_only_successful_orders():
    kite = FakeKite(holdings=[holding("TCS", 5, 3000, 3100)])
    kite.fail_place_order = True
    agent = make_agent("live", kite)
    assert agent.emergency_square_off_all() == 0


def test_live_square_off_when_unauthenticated_returns_zero():
    agent = make_agent("live", kite=None)
    assert agent.emergency_square_off_all() == 0


def test_live_square_off_when_holdings_unreadable_returns_zero():
    class Broken(FakeKite):
        def holdings(self):
            raise ConnectionError("down")

    agent = make_agent("live", Broken())
    assert agent.emergency_square_off_all() == 0


def test_paper_square_off_closes_positions():
    agent = make_agent("paper")
    for sym in ("A", "B"):
        agent.paper_broker.place_buy_order(sym, 10, 100.0, 90.0)
    assert agent.emergency_square_off_all() == 2
    assert agent.paper_broker.positions == {}


# ------------------------------------------------------------------ position rows / stops
def test_live_position_rows_include_overnight_holdings():
    kite = FakeKite(holdings=[holding("TCS", 5, 3000, 3300)])
    rows = make_agent("live", kite).get_position_rows()
    assert len(rows) == 1
    row = rows[0]
    assert row["symbol"] == "TCS" and row["quantity"] == 5
    assert row["pnl"] == pytest.approx(1500.0)
    assert row["return_pct"] == pytest.approx(10.0)
    assert row["stop_loss"] is None  # lives on Zerodha as a GTT


def test_paper_position_rows_have_same_keys_as_live():
    kite = FakeKite(holdings=[holding("TCS", 5, 3000, 3300)])
    paper = make_agent("paper")
    paper.paper_broker.place_buy_order("TCS", 5, 3000.0, 2800.0)
    assert set(paper.get_position_rows()[0]) == set(make_agent("live", kite).get_position_rows()[0])


def test_live_update_raises_gtt_only_after_ten_percent_gain():
    kite = FakeKite(
        holdings=[holding("WINNER", 10, 100, 130), holding("FLAT", 10, 100, 105)],
        gtts=[active_gtt("WINNER", 90.0, 1), active_gtt("FLAT", 90.0, 2)],
    )
    agent = make_agent("live", kite)
    updated = {u["symbol"]: u for u in agent.update_positions_and_stops()}
    assert updated["WINNER"]["stop_raised"] is True
    assert updated["FLAT"]["stop_raised"] is False
    assert [m["trigger_id"] for m in kite.modified_gtts] == [1]
    assert kite.modified_gtts[0]["trigger_values"] == [pytest.approx(119.6)]  # 8% under 130


def test_live_update_never_lowers_an_already_raised_trigger():
    kite = FakeKite(holdings=[holding("WINNER", 10, 100, 130)], gtts=[active_gtt("WINNER", 125.0, 1)])
    agent = make_agent("live", kite)
    assert agent.update_positions_and_stops()[0]["stop_raised"] is False
    assert kite.modified_gtts == []


# ------------------------------------------------------------------ circuit breaker
def test_live_circuit_breaker_trips_on_realised_plus_unrealised_loss():
    kite = FakeKite(positions=[{"tradingsymbol": "X", "quantity": 0, "realised": -1500.0, "unrealised": -800.0}])
    agent = make_agent("live", kite)  # limit is 2% of 100000 = 2000
    agent.refresh_circuit_breaker()
    assert agent.risk_mgr.circuit_breaker_triggered is True


def test_live_circuit_breaker_stays_off_for_small_loss():
    kite = FakeKite(positions=[{"tradingsymbol": "X", "quantity": 1, "realised": -500.0, "unrealised": -300.0}])
    agent = make_agent("live", kite)
    agent.refresh_circuit_breaker()
    assert agent.risk_mgr.circuit_breaker_triggered is False


def test_live_circuit_breaker_unchanged_when_pnl_unreadable():
    class Broken(FakeKite):
        def positions(self):
            raise ConnectionError("down")

    agent = make_agent("live", Broken())
    agent.refresh_circuit_breaker()
    assert agent.risk_mgr.circuit_breaker_triggered is False


def test_paper_circuit_breaker_uses_today_realised_net_of_charges_and_open_loss():
    agent = make_agent("paper")
    agent.paper_broker.slippage_pct = 0.0
    agent.paper_broker.place_buy_order("A", 100, 100.0, 80.0)
    agent.paper_broker.place_sell_order("A", price=85.0)  # -1500 realised before charges
    agent.paper_broker.place_buy_order("B", 10, 100.0, 80.0)
    agent.paper_broker.positions["B"].current_price = 95.0  # -50 unrealised
    agent.refresh_circuit_breaker()
    assert agent.risk_mgr.circuit_breaker_triggered is False  # -1550 - charges still above -2000
    agent.paper_broker.positions["B"].current_price = 40.0  # -600 unrealised -> beyond the 2000 limit
    agent.refresh_circuit_breaker()
    assert agent.risk_mgr.circuit_breaker_triggered is True


def test_tripped_breaker_blocks_new_entries_then_resets():
    agent = make_agent("paper")
    agent.risk_mgr.update_pnl(-5000.0, 0.0)
    sig = TradeSignal("TCS", SignalType.BUY, 1000.0, 900.0, 0.0, datetime.now())
    assert agent.order_mgr.execute_signal(sig) is None
    agent.risk_mgr.update_pnl(0.0, 0.0)
    assert agent.order_mgr.execute_signal(sig)["status"] == "COMPLETE"


# ------------------------------------------------------------------ auth + scan
def test_initialize_auth_without_api_key_reports_missing_key():
    agent = make_agent("paper")
    agent.auth_mgr.api_key = ""
    assert agent.initialize_auth() == {"authenticated": False, "reason": "Missing API Key in .env"}


def test_scan_and_execute_executes_signals_in_screener_order(monkeypatch):
    agent = make_agent("paper", max_positions=3)
    sigs = [TradeSignal(s, SignalType.BUY, 100.0, 90.0, 0.0, datetime.now()) for s in ("BEST", "MID", "LAST")]
    monkeypatch.setattr(agent.screener, "scan_and_generate_signals", lambda symbols: sigs)
    monkeypatch.setattr(agent, "update_positions_and_stops", lambda: [])
    executed = agent.scan_and_execute(["BEST", "MID", "LAST"])
    assert [t["symbol"] for t in executed] == ["BEST", "MID", "LAST"]


def test_scan_and_execute_respects_slot_limit(monkeypatch):
    agent = make_agent("paper", max_positions=2)
    sigs = [TradeSignal(s, SignalType.BUY, 100.0, 90.0, 0.0, datetime.now()) for s in ("A", "B", "C")]
    monkeypatch.setattr(agent.screener, "scan_and_generate_signals", lambda symbols: sigs)
    monkeypatch.setattr(agent, "update_positions_and_stops", lambda: [])
    assert [t["symbol"] for t in agent.scan_and_execute(["A", "B", "C"])] == ["A", "B"]
    assert set(agent.paper_broker.positions) == {"A", "B"}


def test_account_overview_live_sums_cash_and_holdings():
    kite = FakeKite(holdings=[holding("TCS", 5, 3000, 3300)], cash=50000.0)
    agent = make_agent("live", kite)
    agent.auth_mgr.is_authenticated = lambda: True
    overview = agent.get_account_overview()
    assert overview["available_cash"] == 50000.0
    assert overview["portfolio_value"] == pytest.approx(50000.0 + 5 * 3300)
