import pytest
from datetime import datetime
import pandas as pd

from src.strategies.ema_momentum import EMAMomentumBreakout
from src.strategies.fno_momentum import FnODirectionalMomentum
from src.strategies.relative_strength import RelativeStrengthMomentum
from src.strategies.pattern_breakout import ChampionshipPatternBreakout
from src.data.historical import HistoricalDataManager


def test_indicator_calculation():
    strategy = EMAMomentumBreakout()
    from_date = datetime(2024, 1, 1)
    to_date = datetime(2024, 12, 31)

    df = HistoricalDataManager.generate_mock_ohlcv("TEST", from_date, to_date)
    assert not df.empty

    df_ind = strategy.calculate_indicators(df)
    assert "ema_20" in df_ind.columns
    assert "ema_50" in df_ind.columns
    assert "ema_200" in df_ind.columns
    assert "rsi" in df_ind.columns
    assert "atr" in df_ind.columns


def test_fno_directional_momentum():
    strategy = FnODirectionalMomentum()
    from_date = datetime(2024, 1, 1)
    to_date = datetime(2024, 12, 31)
    df = HistoricalDataManager.generate_mock_ohlcv("^NSEI", from_date, to_date)

    df_ind = strategy.calculate_indicators(df)
    assert "ema_13" in df_ind.columns
    assert "ema_34" in df_ind.columns
    assert "rsi" in df_ind.columns


def test_relative_strength_momentum():
    strategy = RelativeStrengthMomentum()
    from_date = datetime(2024, 1, 1)
    to_date = datetime(2024, 12, 31)
    df = HistoricalDataManager.generate_mock_ohlcv("TITAN", from_date, to_date)

    df_ind = strategy.calculate_indicators(df)
    assert "momentum_score" in df_ind.columns
    assert "rsi" in df_ind.columns


def test_championship_pattern_breakout():
    strategy = ChampionshipPatternBreakout()
    from_date = datetime(2024, 1, 1)
    to_date = datetime(2024, 12, 31)
    df = HistoricalDataManager.generate_mock_ohlcv("TRENT", from_date, to_date)

    df_ind = strategy.calculate_indicators(df)
    assert "pivot_high" in df_ind.columns
    assert "pivot_low" in df_ind.columns
    assert "atr_ratio" in df_ind.columns
    assert "vol_ratio" in df_ind.columns
