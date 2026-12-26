from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from src.screener.screener import StockScreener, _wilder_atr, _wilder_rsi
from src.strategies.base import BaseStrategy, SignalType, TradeSignal
from src.strategies.ema_momentum import EMAMomentumBreakout
from src.strategies.fno_momentum import FnODirectionalMomentum
from src.strategies.relative_strength import RelativeStrengthMomentum


class StubData:
    """Serves prepared frames instead of downloading anything."""

    def __init__(self, feed):
        self.feed = feed

    def get_multi_decade_batch(self, symbols, from_date, to_date, **kwargs):
        return {s: self.feed[s] for s in symbols if s in self.feed}


def ohlcv(close, vol=1_000_000.0):
    close = np.asarray(close, dtype=float)
    idx = pd.bdate_range("2023-01-02", periods=len(close))
    df = pd.DataFrame(
        {"open": close, "high": close * 1.01, "low": close * 0.99, "close": close, "volume": vol}, index=idx
    )
    df.index.name = "date"
    return df


def uptrend(n=300, slope=0.002):
    return ohlcv(100.0 * np.exp(slope * np.arange(n)))


def pullback(n=300):
    """Long uptrend, then a dip that closes under the 20 EMA but stays above the 50 EMA and 200 EMA."""
    c = 100.0 * np.exp(0.003 * np.arange(n))
    c[-4:] *= np.array([0.99, 0.97, 0.96, 0.95])
    return ohlcv(c)


def downtrend(n=300):
    return ohlcv(300.0 * np.exp(-0.002 * np.arange(n)))


class FixedSignalStrategy(BaseStrategy):
    """Fires a BUY for the symbols listed in `buy_symbols`."""

    def __init__(self, buy_symbols):
        super().__init__("Fixed")
        self.buy_symbols = set(buy_symbols)

    def calculate_indicators(self, df):
        return df

    def generate_signal(self, df, symbol):
        if symbol in self.buy_symbols:
            return TradeSignal(symbol, SignalType.BUY, float(df["close"].iloc[-1]), 1.0, 0.0, datetime.now())
        return None


def test_scan_universe_status_classification():
    feed = {"UP": uptrend(), "DIP": pullback(), "DOWN": downtrend()}
    screener = StockScreener(data_manager=StubData(feed), strategy=EMAMomentumBreakout())
    out = screener.scan_universe(["UP", "DIP", "DOWN"]).set_index("Symbol")
    assert "STRONG UPTREND" in out.loc["UP", "Status"]
    assert "PULLBACK" in out.loc["DIP", "Status"]
    assert "STRONG UPTREND" not in out.loc["DIP", "Status"]
    assert "WEAK" in out.loc["DOWN", "Status"]
    assert out.loc["DOWN", "Stop Loss (₹)"] == "-"
    assert out.loc["UP", "Trend Score"] > out.loc["DOWN", "Trend Score"]


@pytest.mark.parametrize("strategy", [EMAMomentumBreakout(), FnODirectionalMomentum(), RelativeStrengthMomentum()])
def test_scan_universe_works_for_every_strategy_with_same_display_columns(strategy):
    screener = StockScreener(data_manager=StubData({"UP": uptrend()}), strategy=strategy)
    out = screener.scan_universe(["UP"])
    assert not out.empty
    for col in ("RSI", "20 EMA (₹)", "50 EMA (₹)", "200 EMA (₹)", "Stop Loss (₹)", "Target (₹)", "Trend Score"):
        assert col in out.columns
    row = out.iloc[0]
    assert row["20 EMA (₹)"] > row["50 EMA (₹)"] > row["200 EMA (₹)"]  # EMAs identical regardless of strategy


def test_scan_universe_skips_missing_and_short_history_symbols():
    feed = {"OK": uptrend(), "SHORT": uptrend(n=30)}
    screener = StockScreener(data_manager=StubData(feed), strategy=EMAMomentumBreakout())
    assert list(screener.scan_universe(["OK", "SHORT", "NODATA"])["Symbol"]) == ["OK"]


def test_scan_universe_with_no_data_returns_empty_frame():
    screener = StockScreener(data_manager=StubData({}), strategy=EMAMomentumBreakout())
    assert screener.scan_universe(["NODATA"]).empty


def test_signals_are_ranked_by_three_month_return():
    slow = ohlcv(100.0 * np.exp(0.001 * np.arange(300)))
    fast = ohlcv(100.0 * np.exp(0.006 * np.arange(300)))
    mid = ohlcv(100.0 * np.exp(0.003 * np.arange(300)))
    screener = StockScreener(
        data_manager=StubData({"SLOW": slow, "FAST": fast, "MID": mid}), strategy=FixedSignalStrategy({"SLOW", "FAST", "MID"})
    )
    signals = screener.scan_and_generate_signals(["SLOW", "FAST", "MID"])
    assert [s.symbol for s in signals] == ["FAST", "MID", "SLOW"]
    scores = [s.metadata["rank_score"] for s in signals]
    assert scores == sorted(scores, reverse=True)
    assert scores[0] == pytest.approx(np.exp(0.006 * 63) - 1.0, rel=1e-6)


def test_only_buy_signals_are_returned():
    class SellOnly(FixedSignalStrategy):
        def generate_signal(self, df, symbol):
            return TradeSignal(symbol, SignalType.SELL, 1.0, 0.0, 0.0, datetime.now())

    screener = StockScreener(data_manager=StubData({"A": uptrend()}), strategy=SellOnly({"A"}))
    assert screener.scan_and_generate_signals(["A"]) == []


def test_wilder_rsi_extremes_and_midpoint():
    assert _wilder_rsi(pd.Series(np.arange(1.0, 60.0))) == 100.0  # only gains
    assert _wilder_rsi(pd.Series(np.arange(60.0, 1.0, -1.0))) == pytest.approx(0.0, abs=1e-6)
    assert _wilder_rsi(pd.Series([100.0] * 40)) == 50.0
    alternating = pd.Series([100.0, 101.0] * 40)
    assert 45 < _wilder_rsi(alternating) < 60


def test_wilder_atr_matches_constant_range():
    df = pd.DataFrame({"high": [102.0] * 60, "low": [98.0] * 60, "close": [100.0] * 60})
    assert _wilder_atr(df) == pytest.approx(4.0, rel=1e-6)
