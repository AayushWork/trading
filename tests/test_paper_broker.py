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
