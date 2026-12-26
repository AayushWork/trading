"""
Minervini-style (SEPA) building blocks on daily panels (dates x symbols). Pure functions, no I/O.

Implemented (technical part only):
- trend template (Stage 2 uptrend, within 25% of the 52-week high, 30% above the 52-week low)
- relative-strength rank (IBD-style weighted 3/6/9/12-month return, percentile within the eligible universe)
- volatility-contraction base: three consecutive 15-session windows with shrinking high-low range, volume dry-up,
  then a close above the base's high on volume
- market regime from an index (Stage 2 test applied to the index)
Not implemented: earnings/sales growth screens (no data source), discretion, shorts.
"""
from typing import Dict, Optional

import numpy as np
import pandas as pd

BASE_WINDOW = 15  # sessions per contraction window (three windows = about nine weeks)
MAX_FINAL_RANGE = 0.10  # last contraction must be tighter than 10% high-to-low
DRYUP_RATIO = 0.90  # mean volume of the prior 10 sessions vs the prior 50-session mean
BREAKOUT_VOLUME = 1.40  # breakout-day volume vs the prior 50-session mean
MAX_EXTENSION = 0.05  # do not chase more than 5% above the pivot
LIQ_WINDOW = 60
MIN_MEDIAN_TURNOVER = 5e7


def build_ohlcv_panels(feed: Dict[str, pd.DataFrame]) -> Dict[str, pd.DataFrame]:
    """Aligned open/high/low/close/volume matrices (dates x symbols)."""
    close = pd.DataFrame({s: d["close"] for s, d in feed.items()}).sort_index()
    panels = {"close": close}
    for col in ("open", "high", "low", "volume"):
        panels[col] = pd.DataFrame({s: d[col] for s, d in feed.items()}).reindex(close.index)
    return panels


def membership_mask(index: pd.DatetimeIndex, columns, membership: Optional[pd.DataFrame]) -> pd.DataFrame:
    """Bool panel: symbol was an index member on that date. All True when `membership` is None."""
    if membership is None:
        return pd.DataFrame(True, index=index, columns=columns)
    mask = pd.DataFrame(False, index=index, columns=columns)
    for row in membership[membership.symbol.isin(columns)].itertuples():
        end = row.valid_to if pd.notna(row.valid_to) else index[-1] + pd.Timedelta(days=1)
        mask.loc[(index >= row.valid_from) & (index < end), row.symbol] = True
    return mask


def liquidity_mask(close: pd.DataFrame, volume: pd.DataFrame) -> pd.DataFrame:
    value = (close * volume).rolling(LIQ_WINDOW, min_periods=LIQ_WINDOW).median()
    return value > MIN_MEDIAN_TURNOVER


def trend_template(close: pd.DataFrame, high: pd.DataFrame, low: pd.DataFrame) -> pd.DataFrame:
    """Minervini's trend template without the RS-rank rule (see `rs_rating`)."""
    sma50 = close.rolling(50).mean()
    sma150 = close.rolling(150).mean()
    sma200 = close.rolling(200).mean()
    hi52 = high.rolling(252).max()
    lo52 = low.rolling(252).min()
    return (
        (close > sma150)
        & (close > sma200)
        & (sma150 > sma200)
        & (sma200 > sma200.shift(21))  # 200-day average rising for at least a month
        & (sma50 > sma150)
        & (sma50 > sma200)
        & (close > sma50)
        & (close >= 1.30 * lo52)
        & (close >= 0.75 * hi52)
    )


def rs_rating(close: pd.DataFrame, universe: pd.DataFrame) -> pd.DataFrame:
    """0-100 percentile of the weighted 3/6/9/12-month return, ranked only among `universe` symbols each day."""
    score = (
        0.4 * (close / close.shift(63) - 1)
        + 0.2 * (close / close.shift(126) - 1)
        + 0.2 * (close / close.shift(189) - 1)
        + 0.2 * (close / close.shift(252) - 1)
    )
    return score.where(universe).rank(axis=1, pct=True) * 100.0


def pivot_level(high: pd.DataFrame) -> pd.DataFrame:
    """High of the 15 sessions before each date (the base's pivot)."""
    return high.rolling(BASE_WINDOW).max().shift(1)


def contraction_breakout(p: Dict[str, pd.DataFrame], require_contraction: bool = True) -> pd.DataFrame:
    """
    Breakout bar of a base: close above the prior 15-session high, on volume, not extended, after (optionally)
    three shrinking contraction windows and a volume dry-up. All base measurements use bars before the breakout bar.
    """
    close, high, low, volume = p["close"], p["high"], p["low"], p["volume"]
    pivot = pivot_level(high)
    breakout = (close > pivot) & (close <= pivot * (1 + MAX_EXTENSION))
    avg50 = volume.rolling(50).mean().shift(1)
    breakout &= volume >= BREAKOUT_VOLUME * avg50
    if not require_contraction:
        return breakout

    rng = (high.rolling(BASE_WINDOW).max() - low.rolling(BASE_WINDOW).min()) / high.rolling(BASE_WINDOW).max()
    r3, r2, r1 = rng.shift(1), rng.shift(1 + BASE_WINDOW), rng.shift(1 + 2 * BASE_WINDOW)
    shrinking = (r1 > r2) & (r2 > r3) & (r3 <= MAX_FINAL_RANGE)
    dry = volume.rolling(10).mean().shift(1) <= DRYUP_RATIO * avg50
    return breakout & shrinking & dry


def market_regime(index_close: pd.Series, mode: str = "stage2") -> pd.Series:
    """
    True when the index is in an uptrend. 'stage2': close > 50-day > 200-day average. 'sma200': close > 200-day.
    """
    sma50, sma200 = index_close.rolling(50).mean(), index_close.rolling(200).mean()
    if mode == "sma200":
        return (index_close > sma200).fillna(False)
    return ((index_close > sma50) & (sma50 > sma200)).fillna(False)


def sepa_signals(
    p: Dict[str, pd.DataFrame],
    universe: pd.DataFrame,
    min_rs: float = 70.0,
    require_contraction: bool = True,
) -> Dict[str, pd.DataFrame]:
    """Entry signals (decided on the close, filled at the next open) plus the RS rating used to rank them."""
    template = trend_template(p["close"], p["high"], p["low"])
    rs = rs_rating(p["close"], universe)
    signal = template & (rs >= min_rs) & contraction_breakout(p, require_contraction) & universe
    return {"signal": signal.fillna(False), "rs": rs, "pivot": pivot_level(p["high"])}
