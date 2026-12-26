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


def test_market_sentiment_without_data_is_unknown_not_a_fake_score():
    from src.strategies.adaptive_meta import AdaptiveChampionEngine, MarketRegime

    for empty in (None, pd.DataFrame({"close": [1.0] * 10})):
        result = AdaptiveChampionEngine.classify_market_sentiment(empty)
        assert result["regime"] == MarketRegime.UNKNOWN
        assert result["score"] is None


def test_market_sentiment_bull_and_bear():
    import numpy as np
    from src.strategies.adaptive_meta import AdaptiveChampionEngine, MarketRegime

    idx = pd.bdate_range("2023-01-02", periods=300)
    up = pd.DataFrame({"close": 100.0 * np.exp(0.002 * np.arange(300))}, index=idx)
    down = pd.DataFrame({"close": 300.0 * np.exp(-0.002 * np.arange(300))}, index=idx)
    bull = AdaptiveChampionEngine.classify_market_sentiment(up)
    bear = AdaptiveChampionEngine.classify_market_sentiment(down)
    assert bull["regime"] == MarketRegime.BULL_EXPANSION and bull["score"] == 100
    assert bear["regime"] == MarketRegime.BEAR_CORRECTION and bear["score"] == 0


def test_relative_strength_threshold_is_a_parameter():
    assert RelativeStrengthMomentum().params["momentum_threshold"] == 8.0
    assert RelativeStrengthMomentum({"momentum_threshold": 15.0}).params["momentum_threshold"] == 15.0


def test_strategies_return_no_signal_on_flat_or_tiny_data():
    flat = pd.DataFrame(
        {"open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 1000.0},
        index=pd.bdate_range("2023-01-02", periods=300),
    )
    for strat in (EMAMomentumBreakout(), RelativeStrengthMomentum(), ChampionshipPatternBreakout()):
        assert strat.generate_signal(strat.calculate_indicators(flat), "FLAT") is None
        assert strat.generate_signal(flat.iloc[:5], "TINY") is None

