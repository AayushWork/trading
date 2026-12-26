from datetime import datetime

import pytest

from config.config import RiskConfig
from src.execution.order_manager import OrderManager
from src.risk.risk_manager import RiskManager
from src.strategies.base import SignalType, TradeSignal
from tests.fakes import FakeKite, RecordingNotifier, active_gtt


def make_manager(kite=None, max_positions=3, capital=100000.0, with_risk=True):
    risk = RiskManager(RiskConfig(initial_capital=capital, max_open_positions=max_positions)) if with_risk else None
    notifier = RecordingNotifier()
    mgr = OrderManager(mode="live", kite_client=kite, risk_manager=risk, notifier=notifier)
    return mgr, notifier


def signal(symbol="TCS", kind=SignalType.BUY, price=1000.0, stop=900.0):
    return TradeSignal(
        symbol=symbol, signal_type=kind, entry_price=price, stop_loss=stop, target_price=0.0, timestamp=datetime.now()
    )


# ------------------------------------------------------------------ holdings merge
def test_holdings_include_t1_quantity_and_positions_without_double_count():
    kite = FakeKite(
        holdings=[
            {"tradingsymbol": "TCS", "quantity": 5, "t1_quantity": 2, "average_price": 3000, "last_price": 3100},
            {"tradingsymbol": "OLD", "quantity": 0, "t1_quantity": 0, "average_price": 10, "last_price": 10},
        ],
        positions=[
            {"tradingsymbol": "TCS", "quantity": 7, "average_price": 3000, "last_price": 3100},  # same lot, must not add
            {"tradingsymbol": "INFY", "quantity": 4, "average_price": 1500, "last_price": 1520, "product": "CNC"},
            {"tradingsymbol": "SHORTED", "quantity": -3, "average_price": 100, "last_price": 100},
            {"tradingsymbol": "CLOSED", "quantity": 0, "average_price": 100, "last_price": 100},
        ],
    )
    mgr, _ = make_manager(kite)
    owned = mgr.fetch_live_holdings()
    assert set(owned) == {"TCS", "INFY"}
    assert owned["TCS"]["quantity"] == 7  # 5 settled + 2 in T+1, not 14
    assert owned["INFY"]["quantity"] == 4


def test_fetch_live_holdings_raises_without_client_and_on_api_failure():
    mgr, _ = make_manager(kite=None)
    with pytest.raises(RuntimeError):
        mgr.fetch_live_holdings()

    class Broken(FakeKite):
        def holdings(self):
            raise ConnectionError("down")

    mgr, _ = make_manager(Broken())
    with pytest.raises(ConnectionError):
        mgr.fetch_live_holdings()
    # get_open_positions must degrade to "unknown/empty" instead of crashing the UI
    assert mgr.get_open_positions() == {}


# ------------------------------------------------------------------ buys
def test_live_buy_sizes_by_slot_places_order_and_gtt():
    kite = FakeKite(cash=100000.0, ltp={"TCS": 1000.0})
    mgr, notifier = make_manager(kite, max_positions=2)
    result = mgr.execute_signal(signal(price=1000.0, stop=900.0))

    assert result["status"] == "SUBMITTED"
    assert result["quantity"] == 50  # 100000 / 2 slots / 1000
    order = kite.orders[0]
    assert order["transaction_type"] == "BUY" and order["quantity"] == 50 and order["product"] == "CNC"
    gtt = kite.placed_gtts[0]
    assert gtt["trigger_values"] == [900.0]
    assert gtt["orders"][0]["transaction_type"] == "SELL" and gtt["orders"][0]["quantity"] == 50
    assert gtt["orders"][0]["price"] < 900.0  # limit sits under the trigger so it can fill


def test_live_buy_skipped_when_symbol_already_held_overnight():
    kite = FakeKite(holdings=[{"tradingsymbol": "TCS", "quantity": 3, "t1_quantity": 0, "average_price": 900, "last_price": 950}])
    mgr, _ = make_manager(kite)
    assert mgr.execute_signal(signal("TCS")) is None
    assert kite.orders == []


def test_overnight_holdings_consume_slots():
    holdings = [
        {"tradingsymbol": s, "quantity": 1, "t1_quantity": 0, "average_price": 100, "last_price": 100} for s in ("A", "B", "C")
    ]
    kite = FakeKite(holdings=holdings)
    mgr, _ = make_manager(kite, max_positions=3)
    assert mgr.execute_signal(signal("NEW")) is None
    assert kite.orders == []


def test_live_buy_aborts_when_account_state_unreadable():
    class Broken(FakeKite):
        def holdings(self):
            raise ConnectionError("down")

    kite = Broken()
    mgr, _ = make_manager(kite)
    assert mgr.execute_signal(signal()) is None
    assert kite.orders == []


def test_live_buy_with_insufficient_cash_places_nothing():
    kite = FakeKite(cash=500.0)
    mgr, _ = make_manager(kite)
    assert mgr.execute_signal(signal(price=1000.0)) is None
    assert kite.orders == []


def test_gtt_failure_after_buy_sends_unprotected_alert():
    kite = FakeKite(ltp={"TCS": 1000.0})
    kite.fail_place_gtt = True
    mgr, notifier = make_manager(kite)
    result = mgr.execute_signal(signal())
    assert result["status"] == "SUBMITTED"  # the buy happened
    assert any("UNPROTECTED" in m for m in notifier.messages)


def test_order_failure_returns_none_and_alerts():
    kite = FakeKite()
    kite.fail_place_order = True
    mgr, notifier = make_manager(kite)
    assert mgr.execute_signal(signal()) is None
    assert kite.placed_gtts == []
    assert any("ORDER FAILED" in m for m in notifier.messages)


@pytest.mark.parametrize("qty", [0, None, -5])
def test_place_live_order_refuses_non_positive_quantity(qty):
    kite = FakeKite()
    mgr, _ = make_manager(kite)
    assert mgr._place_live_order("TCS", "SELL", qty, 100.0) is None
    assert kite.orders == []


# ------------------------------------------------------------------ sells
def test_live_sell_uses_held_quantity_and_cancels_gtt_first():
    kite = FakeKite(
        holdings=[{"tradingsymbol": "TCS", "quantity": 8, "t1_quantity": 1, "average_price": 900, "last_price": 950}],
        gtts=[active_gtt("TCS", 850.0, 7), active_gtt("INFY", 1.0, 8)],
    )
    mgr, _ = make_manager(kite)
    result = mgr.execute_signal(signal("TCS", SignalType.SELL, price=950.0, stop=0.0))
    assert result["status"] == "SUBMITTED"
    assert kite.orders[0]["transaction_type"] == "SELL" and kite.orders[0]["quantity"] == 9
    assert kite.deleted_gtts == [7]  # only TCS's trigger, not INFY's


def test_live_sell_of_unheld_symbol_does_nothing():
    kite = FakeKite()
    mgr, _ = make_manager(kite)
    assert mgr.execute_signal(signal("TCS", SignalType.SELL)) is None
    assert kite.orders == []


# ------------------------------------------------------------------ GTT ratchet
def test_modify_gtt_uses_trigger_type_kwarg_and_raises_stop():
    kite = FakeKite(gtts=[active_gtt("TCS", 900.0, 11)])
    mgr, _ = make_manager(kite)
    assert mgr.modify_live_gtt_stop_loss("TCS", new_stop_loss=1000.0, last_price=1100.0, quantity=10) is True
    call = kite.modified_gtts[0]
    assert call["trigger_id"] == 11 and call["trigger_values"] == [1000.0] and call["last_price"] == 1100.0
    assert call["orders"][0]["quantity"] == 10


@pytest.mark.parametrize("new_stop", [900.0, 850.0])  # equal to, or below, the trigger already on Zerodha
def test_modify_gtt_never_lowers_or_repeats_the_trigger(new_stop):
    kite = FakeKite(gtts=[active_gtt("TCS", 900.0)])
    mgr, _ = make_manager(kite)
    assert mgr.modify_live_gtt_stop_loss("TCS", new_stop, last_price=1100.0, quantity=10) is False
    assert kite.modified_gtts == []


def test_modify_gtt_requires_stop_below_last_price():
    kite = FakeKite(gtts=[active_gtt("TCS", 900.0)])
    mgr, _ = make_manager(kite)
    assert mgr.modify_live_gtt_stop_loss("TCS", 1200.0, last_price=1100.0, quantity=10) is False
    assert kite.modified_gtts == []


def test_modify_gtt_without_active_trigger_or_in_paper_mode():
    kite = FakeKite(gtts=[{"id": 1, "status": "triggered", "condition": {"tradingsymbol": "TCS", "trigger_values": [800.0]}}])
    mgr, _ = make_manager(kite)
    assert mgr.modify_live_gtt_stop_loss("TCS", 1000.0, 1100.0, 10) is False

    paper = OrderManager(mode="paper", kite_client=kite)
    assert paper.modify_live_gtt_stop_loss("TCS", 1000.0, 1100.0, 10) is False
    assert kite.modified_gtts == []


def test_cancel_live_gtts_only_deletes_active_ones_for_symbol():
    kite = FakeKite(
        gtts=[
            active_gtt("TCS", 1.0, 1),
            active_gtt("TCS", 2.0, 2),
            {"id": 3, "status": "cancelled", "condition": {"tradingsymbol": "TCS", "trigger_values": [3.0]}},
            active_gtt("INFY", 4.0, 4),
        ]
    )
    mgr, _ = make_manager(kite)
    assert mgr.cancel_live_gtts("TCS") == 2
    assert kite.deleted_gtts == [1, 2]


# ------------------------------------------------------------------ paper mode through the same manager
def test_paper_sell_through_order_manager_does_not_crash():
    mgr = OrderManager(mode="paper", notifier=RecordingNotifier(), risk_manager=RiskManager(RiskConfig(initial_capital=100000.0)))
    buy = mgr.execute_signal(signal("TCS", price=1000.0, stop=900.0))
    assert buy["status"] == "COMPLETE"
    sell = mgr.execute_signal(signal("TCS", SignalType.SELL, price=1100.0, stop=0.0))
    assert sell["status"] == "COMPLETE"
    assert "TCS" not in mgr.paper_broker.positions


def test_paper_duplicate_buy_is_rejected_without_spending_cash():
    mgr = OrderManager(mode="paper", notifier=RecordingNotifier(), risk_manager=None)
    assert mgr.execute_signal(signal("TCS"))["status"] == "COMPLETE"
    cash_after_first = mgr.paper_broker.cash
    assert mgr.execute_signal(signal("TCS")) is None
    assert mgr.paper_broker.cash == cash_after_first
