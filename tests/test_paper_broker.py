import pytest
from src.execution.paper_broker import PaperBroker


def test_paper_buy_and_sell():
    broker = PaperBroker(initial_capital=100000.0, slippage_pct=0.0)

    # Place Buy
    order = broker.place_buy_order(
        symbol="TCS",
        quantity=10,
        price=3500.0,
        stop_loss=3400.0,
        target_price=3700.0,
    )
    assert order.status == "COMPLETE"
    assert broker.cash == 100000.0 - 35000.0
    assert "TCS" in broker.positions
    assert broker.positions["TCS"].quantity == 10

    # Place Sell with Profit
    sell_order = broker.place_sell_order(
        symbol="TCS",
        price=3700.0,
    )
    assert sell_order is not None
    assert sell_order.status == "COMPLETE"
    assert sell_order.pnl == (3700.0 - 3500.0) * 10  # ₹2,000 profit
    assert broker.total_realized_pnl == 2000.0
    assert "TCS" not in broker.positions


def test_stop_loss_trigger():
    broker = PaperBroker(initial_capital=100000.0, slippage_pct=0.0)

    broker.place_buy_order(
        symbol="INFY",
        quantity=20,
        price=1500.0,
        stop_loss=1450.0,
        target_price=1600.0,
    )
    assert "INFY" in broker.positions

    # Price drops to 1445 (SL hit)
    broker.update_market_price("INFY", 1445.0)

    # Position should be closed
    assert "INFY" not in broker.positions
    assert broker.total_realized_pnl == (1445.0 - 1500.0) * 20  # -₹1,100


def test_sell_of_unknown_symbol_returns_none():
    assert PaperBroker().place_sell_order("NOPE", price=100.0) is None


def test_duplicate_buy_is_rejected_and_cash_untouched():
    broker = PaperBroker(initial_capital=100000.0, slippage_pct=0.0)
    broker.place_buy_order("TCS", 10, 1000.0, 900.0)
    cash = broker.cash
    dup = broker.place_buy_order("TCS", 10, 1000.0, 900.0)
    assert dup.status == "REJECTED" and dup.quantity == 0
    assert broker.cash == cash and broker.positions["TCS"].quantity == 10


def test_buy_is_scaled_down_to_available_cash_and_rejected_when_unaffordable():
    broker = PaperBroker(initial_capital=5000.0, slippage_pct=0.0)
    order = broker.place_buy_order("TCS", 100, 1000.0, 900.0)
    assert order.status == "COMPLETE" and order.quantity == 5
    broker2 = PaperBroker(initial_capital=500.0, slippage_pct=0.0)
    assert broker2.place_buy_order("TCS", 1, 1000.0, 900.0).status == "REJECTED"


def test_sell_records_charges_and_cash_reflects_them():
    broker = PaperBroker(initial_capital=100000.0, slippage_pct=0.0)
    broker.place_buy_order("TCS", 10, 1000.0, 900.0)
    sell = broker.place_sell_order("TCS", price=1100.0)
    assert sell.charges > 0 and sell.pnl == 1000.0
    assert broker.cash == pytest.approx(100000.0 + 1000.0 - sell.charges)
    assert broker.total_charges_paid == pytest.approx(sell.charges)


def test_sell_records_holding_days_for_tax():
    from datetime import datetime, timedelta

    broker = PaperBroker(slippage_pct=0.0)
    t0 = datetime(2024, 1, 1)
    broker.place_buy_order("TCS", 10, 1000.0, 900.0, timestamp=t0)
    sell = broker.place_sell_order("TCS", price=1100.0, timestamp=t0 + timedelta(days=400))
    assert sell.holding_days == 400


def test_slippage_worsens_both_fills():
    broker = PaperBroker(initial_capital=100000.0, slippage_pct=0.5)
    buy = broker.place_buy_order("TCS", 10, 1000.0, 900.0)
    sell = broker.place_sell_order("TCS", price=1000.0)
    assert buy.price == 1005.0 and sell.price == 995.0
    assert sell.pnl < 0


def test_trailing_stop_ratchets_up_after_ten_percent_and_never_down():
    broker = PaperBroker(initial_capital=100000.0, slippage_pct=0.0)
    broker.place_buy_order("TCS", 10, 100.0, 90.0)
    broker.update_market_price("TCS", 105.0)
    assert broker.positions["TCS"].stop_loss == 90.0  # not yet +10%
    broker.update_market_price("TCS", 130.0)
    assert broker.positions["TCS"].stop_loss == 119.6
    broker.update_market_price("TCS", 125.0)
    assert broker.positions["TCS"].stop_loss == 119.6  # pullback does not lower it
    broker.update_market_price("TCS", 119.0)
    assert "TCS" not in broker.positions
    assert broker.order_history[-1].reason == "Trailing SL Hit"


def test_target_hit_sells_the_position():
    broker = PaperBroker(initial_capital=100000.0, slippage_pct=0.0)
    broker.place_buy_order("TCS", 10, 100.0, 50.0, target_price=108.0)
    broker.update_market_price("TCS", 109.0)
    assert "TCS" not in broker.positions
    assert broker.order_history[-1].reason == "Target Hit"


def test_portfolio_value_tracks_open_positions():
    broker = PaperBroker(initial_capital=100000.0, slippage_pct=0.0)
    broker.place_buy_order("TCS", 10, 1000.0, 900.0)
    broker.update_market_price("TCS", 1050.0)
    assert broker.portfolio_value == pytest.approx(100000.0 + 500.0)
    assert broker.unrealized_pnl == pytest.approx(500.0)

