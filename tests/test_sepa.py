import numpy as np
import pandas as pd
import pytest

from src.backtest.rotation_backtest import rotation_backtest
from src.backtest.sepa_backtest import sepa_backtest
from src.strategies.sepa import (
    contraction_breakout,
    market_regime,
    membership_mask,
    rs_rating,
    sepa_signals,
    trend_template,
)

DATES = pd.bdate_range("2020-01-01", periods=400)


def ohlcv(close, volume=1_000_000.0, spread=0.0):
    close = np.asarray(close, dtype=float)
    idx = DATES[: len(close)]
    return {
        "close": pd.DataFrame({"X": close}, index=idx),
        "open": pd.DataFrame({"X": close}, index=idx),
        "high": pd.DataFrame({"X": close * (1 + spread)}, index=idx),
        "low": pd.DataFrame({"X": close * (1 - spread)}, index=idx),
        "volume": pd.DataFrame({"X": np.full(len(close), volume) if np.isscalar(volume) else volume}, index=idx),
    }


def test_trend_template_accepts_steady_uptrend_and_rejects_downtrend():
    up = ohlcv(100 * 1.003 ** np.arange(400), spread=0.01)
    down = ohlcv(100 * 0.997 ** np.arange(400), spread=0.01)
    assert bool(trend_template(up["close"], up["high"], up["low"])["X"].iloc[-1])
    assert not bool(trend_template(down["close"], down["high"], down["low"])["X"].iloc[-1])
    assert not trend_template(up["close"], up["high"], up["low"])["X"].iloc[:200].any()  # needs a full window


def test_trend_template_requires_price_within_25pct_of_the_high():
    close = 100 * 1.003 ** np.arange(400)
    close[-30:] = close[-31] * np.linspace(1.0, 0.70, 30)  # sharp drop from the high
    p = ohlcv(close, spread=0.0)
    assert not bool(trend_template(p["close"], p["high"], p["low"])["X"].iloc[-1])


def test_rs_rating_ranks_within_universe_only():
    n = 300
    close = pd.DataFrame(
        {"A": 100 * 1.004 ** np.arange(n), "B": 100 * 1.002 ** np.arange(n), "C": 100 * 1.001 ** np.arange(n)}, index=DATES[:n]
    )
    universe = pd.DataFrame(True, index=close.index, columns=close.columns)
    r = rs_rating(close, universe).iloc[-1]
    assert r["A"] > r["B"] > r["C"] and r["A"] == pytest.approx(100.0)
    universe["A"] = False  # A is outside the eligible universe: it gets no rank and B becomes the leader
    r2 = rs_rating(close, universe).iloc[-1]
    assert np.isnan(r2["A"]) and r2["B"] == pytest.approx(100.0)


def base_then_breakout(volume_surge=3.0):
    """Quiet uptrend, then three shrinking 15-session ranges, then a breakout bar on volume."""
    n = 400
    close = 100 * 1.002 ** np.arange(n)
    high, low = close.copy(), close.copy()
    start = n - 50
    level = close[start]
    for k, rng in enumerate((0.20, 0.12, 0.06)):
        sl = slice(start + 15 * k, start + 15 * (k + 1))
        mid = np.linspace(level, level, 15)
        close[sl] = mid
        high[sl] = level * (1 + rng / 2)
        low[sl] = level * (1 - rng / 2)
    close[n - 5 :] = level
    high[n - 5 :] = level * 1.03
    low[n - 5 :] = level * 0.97
    close[-1] = level * 1.04  # closes above the base high (level * 1.03) but within 5% of it
    high[-1] = level * 1.045
    vol = np.full(n, 1_000_000.0)
    vol[-11:-1] = 600_000.0  # dry-up
    vol[-1] = 1_000_000.0 * volume_surge
    idx = DATES[:n]
    return {
        "close": pd.DataFrame({"X": close}, index=idx),
        "open": pd.DataFrame({"X": close}, index=idx),
        "high": pd.DataFrame({"X": high}, index=idx),
        "low": pd.DataFrame({"X": low}, index=idx),
        "volume": pd.DataFrame({"X": vol}, index=idx),
    }


def test_contraction_breakout_needs_shrinking_ranges_dryup_and_volume():
    p = base_then_breakout()
    assert bool(contraction_breakout(p)["X"].iloc[-1])
    assert not bool(contraction_breakout(base_then_breakout(volume_surge=1.0))["X"].iloc[-1])  # no volume surge
    flat = base_then_breakout()
    flat["volume"].iloc[-11:-1] = 1_000_000.0  # no dry-up
    assert not bool(contraction_breakout(flat)["X"].iloc[-1])
    assert bool(contraction_breakout(flat, require_contraction=False)["X"].iloc[-1])


def test_market_regime_stage2():
    up = pd.Series(100 * 1.002 ** np.arange(400), index=DATES)
    down = pd.Series(100 * 0.998 ** np.arange(400), index=DATES)
    assert bool(market_regime(up).iloc[-1]) and not bool(market_regime(down).iloc[-1])
    assert not market_regime(up).iloc[:150].any()  # no verdict without a full 200-day window


def test_membership_mask_respects_valid_dates():
    idx = DATES[:10]
    mem = pd.DataFrame({"symbol": ["A", "A"], "valid_from": [idx[2], idx[7]], "valid_to": [idx[5], pd.NaT]})
    m = membership_mask(idx, ["A", "B"], mem)
    assert list(m["A"]) == [False, False, True, True, True, False, False, True, True, True]
    assert not m["B"].any()
    assert membership_mask(idx, ["A"], None)["A"].all()


# ------------------------------------------------------------------ sepa_backtest
def sim_panels(path):
    path = np.asarray(path, dtype=float)
    idx = DATES[: len(path)]
    mk = lambda arr: pd.DataFrame({"X": arr}, index=idx)
    return {"close": mk(path), "open": mk(path), "high": mk(path * 1.001), "low": mk(path * 0.999), "volume": mk(np.full(len(path), 1e6))}


def one_signal(p, day):
    sig = pd.DataFrame(False, index=p["close"].index, columns=["X"])
    sig.iloc[day] = True
    return {"signal": sig, "rs": pd.DataFrame(90.0, index=sig.index, columns=sig.columns), "pivot": p["high"] * 1.0}


def test_sepa_sizes_by_risk_and_exits_at_the_stop():
    path = np.concatenate([np.full(100, 100.0), np.full(40, 100.0), np.full(40, 90.0)])  # then a gap down below the 7% stop
    p = sim_panels(path)
    r = sepa_backtest(p, one_signal(p, 100), DATES[60], capital=1_000_000.0, risk_pct=0.0125, stop_pct=0.07, cost_per_side=0.0)
    t = r["trade_log"][0]
    assert t["reason"] == "stop"
    # risk 1.25% of 1,000,000 over a 7 per share stop distance, capped at 25% of equity (2,500 shares)
    assert t["exit"] == pytest.approx(90.0)  # gapped through the 93 stop, filled at the open
    assert r["equity_curve"].iloc[-1] == pytest.approx(1_000_000.0 - 1785 * 10.0, rel=0.01)


def test_sepa_position_cap_and_no_new_entry_when_regime_off():
    path = np.full(200, 100.0)
    p = sim_panels(path)
    r = sepa_backtest(p, one_signal(p, 100), DATES[60], capital=1_000_000.0, risk_pct=0.5, cost_per_side=0.0)
    assert r["avg_invested_pct"] <= 25.0 + 1e-6  # the 25% cap binds, never leveraged
    off = pd.Series(False, index=p["close"].index)
    r2 = sepa_backtest(p, one_signal(p, 100), DATES[60], regime=off, capital=1_000_000.0)
    assert r2["trades"] == 0 and r2["avg_invested_pct"] == 0.0


def test_sepa_open_gap_above_pivot_is_not_chased():
    path = np.full(200, 100.0)
    p = sim_panels(path)
    p["open"].iloc[101] = 110.0  # gaps 10% above the pivot
    r = sepa_backtest(p, one_signal(p, 100), DATES[60], capital=1_000_000.0, cost_per_side=0.0)
    assert r["avg_invested_pct"] == 0.0


# ------------------------------------------------------------------ rotation_backtest extensions
def test_rotation_backtest_eligible_and_regime_filters():
    from tests.test_momentum_rotation import DATES as RD, LOOKBACK, make_feed

    feed = make_feed()
    start = RD[LOOKBACK + 30]
    base = rotation_backtest(feed, start, top_n=2, capital=100000.0, cost_per_side=0.0)
    only_cd = pd.DataFrame(False, index=RD, columns=list(feed))
    only_cd[["C", "D"]] = True
    restricted = rotation_backtest(feed, start, top_n=2, capital=100000.0, cost_per_side=0.0, eligible=only_cd)
    assert restricted["cagr_pct"] < base["cagr_pct"]
    off = pd.Series(False, index=RD)
    flat = rotation_backtest(feed, start, top_n=2, capital=100000.0, cost_per_side=0.0, regime=off)
    assert flat["trades"] == 0 and flat["cagr_pct"] == 0


def test_sepa_leverage_borrows_and_pays_interest():
    path = np.full(200, 100.0)
    p = sim_panels(path)
    sig = one_signal(p, 100)
    plain = sepa_backtest(p, sig, DATES[60], capital=1_000_000.0, risk_pct=0.5, max_position_pct=1.5, cost_per_side=0.0)
    levered = sepa_backtest(p, sig, DATES[60], capital=1_000_000.0, risk_pct=0.5, max_position_pct=1.5, cost_per_side=0.0, leverage=2.0)
    assert plain["avg_invested_pct"] <= 100.0 + 1e-6  # cash only
    assert levered["avg_invested_pct"] > 100.0  # borrowed
    assert levered["equity_curve"].iloc[-1] < plain["equity_curve"].iloc[-1]  # flat prices: the loan costs interest
