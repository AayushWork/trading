import numpy as np
import pandas as pd
import pytest

from src.strategies.base import SignalType
from src.strategies.pattern_breakout import ChampionshipPatternBreakout

N = 400


def vcp_frame(slope=0.003, tight_range=0.003, breakout_volume=2_000_000, dryup_volume=500_000, jump=0.02):
    """
    Steady uptrend, 15 tight/quiet bars, then a high-volume breakout bar on the last row.
    Each keyword weakens exactly one VCP filter so tests can show it blocks the signal.
    """
    idx = pd.bdate_range("2023-01-02", periods=N)
    close = 100.0 * np.exp(slope * np.arange(N))
    close[-1] = close[-2] * (1.0 + jump)
    rng = np.full(N, 0.02)
    rng[-16:-1] = tight_range
    high = close * (1.0 + rng / 2 + 0.0)
    low = close * (1.0 - rng / 2)
    open_ = close.copy()
    open_[-1] = close[-2]
    low[-1] = close[-2]
    high[-1] = close[-1] * 1.003
    volume = np.full(N, 1_000_000.0)
    volume[-6:-1] = dryup_volume
    volume[-1] = breakout_volume
    df = pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": volume}, index=idx)
    df.index.name = "date"
    return df


@pytest.fixture
def strat():
    return ChampionshipPatternBreakout()


def last_signal(strat, df):
    return strat.generate_signal(df, "TEST")


def test_full_setup_produces_buy_with_atr_stop(strat):
    sig = last_signal(strat, vcp_frame())
    assert sig is not None and sig.signal_type == SignalType.BUY
    ind = strat.calculate_indicators(vcp_frame())
    assert sig.entry_price == pytest.approx(ind["close"].iloc[-1], abs=0.01)
    assert sig.stop_loss == pytest.approx(ind["close"].iloc[-1] - 1.8 * ind["atr_20"].iloc[-1], abs=0.01)
    assert 0 < sig.stop_loss < sig.entry_price
    assert sig.target_price == 0.0  # open-ended, trailing stop rides the trend


@pytest.mark.parametrize(
    "kwargs, why",
    [
        ({"breakout_volume": 1_000_000}, "breakout volume below 1.4x average"),
        ({"dryup_volume": 1_000_000}, "no volume dry-up before the breakout"),
        ({"tight_range": 0.02}, "no volatility contraction"),
        ({"slope": 0.0005}, "less than 30% above the 52-week low"),
        ({"jump": 0.0}, "no close above the 10-day pivot"),
    ],
)
def test_each_filter_blocks_the_signal(strat, kwargs, why):
    assert last_signal(strat, vcp_frame(**kwargs)) is None, why


def test_downtrend_is_blocked_by_stage_two_filter(strat):
    assert last_signal(strat, vcp_frame(slope=-0.001)) is None


def test_price_far_below_52_week_high_is_blocked(strat):
    df = vcp_frame()
    df.iloc[-100, df.columns.get_loc("high")] = df["close"].iloc[-1] * 2.0  # old blow-off top
    assert last_signal(strat, df) is None


def test_signal_is_not_emitted_on_the_bar_before_the_breakout(strat):
    df = vcp_frame()
    assert last_signal(strat, df.iloc[:-1]) is None


def test_vectorized_and_single_bar_paths_agree(strat):
    df = vcp_frame()
    vec = strat.generate_signals_vectorized(df, "TEST")
    single = last_signal(strat, df)
    assert df.index[-1] in vec
    assert vec[df.index[-1]].entry_price == single.entry_price
    assert vec[df.index[-1]].stop_loss == single.stop_loss
    buys = [t for t, s in vec.items() if s.signal_type == SignalType.BUY]
    assert buys == [df.index[-1]]  # no other bar in this series qualifies


def test_exit_signal_when_close_falls_below_50_ema(strat):
    df = vcp_frame(jump=0.0)
    df.iloc[-1, df.columns.get_loc("close")] = df["close"].iloc[-2] * 0.85
    sig = last_signal(strat, df)
    assert sig is not None and sig.signal_type == SignalType.SELL
    assert strat.generate_signals_vectorized(df, "TEST")[df.index[-1]].signal_type == SignalType.SELL


def test_short_history_gives_no_signal(strat):
    assert last_signal(strat, vcp_frame().iloc[-100:]) is None


def test_params_override_thresholds():
    strict = ChampionshipPatternBreakout({"breakout_volume_ratio": 5.0})
    assert last_signal(strict, vcp_frame()) is None
    assert ChampionshipPatternBreakout().params["breakout_volume_ratio"] == 1.4
