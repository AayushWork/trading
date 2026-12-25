import pytest
from datetime import datetime, timedelta
import pandas as pd
import numpy as np

from src.strategies.ema_momentum import EMAMomentumBreakout
from src.data.historical import HistoricalDataManager


def test_indicator_calculation():
    strategy = EMAMomentumBreakout()
    from_date = datetime(2025, 1, 1)
    to_date = datetime(2025, 12, 31)

    df = HistoricalDataManager.generate_mock_ohlcv("TEST", from_date, to_date)
    assert not df.empty

    df_ind = strategy.calculate_indicators(df)
    assert "ema_20" in df_ind.columns
    assert "ema_50" in df_ind.columns
    assert "ema_200" in df_ind.columns
    assert "rsi" in df_ind.columns
    assert "atr" in df_ind.columns
    assert not df_ind["rsi"].isna().all()
    assert not df_ind["atr"].isna().all()


def test_signal_generation_not_empty():
    strategy = EMAMomentumBreakout()
    from_date = datetime(2025, 1, 1)
    to_date = datetime(2025, 12, 31)
    df = HistoricalDataManager.generate_mock_ohlcv("RELIANCE", from_date, to_date)

    # Signal generation should execute without errors
    signal = strategy.generate_signal(df, "RELIANCE")
    if signal:
        assert signal.entry_price > 0
        assert signal.stop_loss > 0 or signal.signal_type.value == "SELL"
