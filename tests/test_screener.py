import pytest
from src.screener.screener import StockScreener
from src.strategies.ema_momentum import EMAMomentumBreakout


def test_stock_screener_execution():
    strategy = EMAMomentumBreakout()
    screener = StockScreener(strategy=strategy)

    # Scan 2 sample symbols
    df = screener.scan_universe(symbols=["RELIANCE", "TCS"])
    assert not df.empty
    assert "Symbol" in df.columns
    assert "Status" in df.columns
    assert "LTP (₹)" in df.columns
    assert "Trend Score" in df.columns
