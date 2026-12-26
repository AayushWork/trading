import pandas as pd
import numpy as np
from typing import Optional, Dict, Any
from datetime import datetime

from src.strategies.base import BaseStrategy, TradeSignal, SignalType
from src.utils.logger import get_logger

logger = get_logger("strategy.pattern_breakout")


class ChampionshipPatternBreakout(BaseStrategy):
    """
    Long-only Volatility Contraction Pattern (VCP) breakout, after Mark Minervini's trend template.

    ENTRY (all must hold on the signal bar, computed on the daily close):
      1. Stage 2 uptrend:  Close > 50 EMA > 200 EMA, and the 200 EMA is higher than 20 bars ago.
      2. Leadership:       Close within 25% of its 52-week high and at least 30% above its 52-week low.
      3. Pivot breakout:   Close crosses above the prior 10-day high.
      4. Contraction:      The bar before the breakout had 5-day ATR <= `vcp_atr_compression_ratio` x 20-day ATR.
      5. Volume dry-up:    Average volume of the 5 bars before the breakout <= `volume_dryup_threshold` x 50-day average.
      6. Volume surge:     Breakout-bar volume >= `breakout_volume_ratio` x 50-day average.
    STOP:  1.8 x 20-day ATR below the signal close (ATR-based, not a fixed 3-5%).
    EXIT:  Close back below the 50 EMA (SELL signal). No profit target; the broker's trailing stop rides trends.

    Not implemented: Minervini's RS-rank >= 70 (needs a universe), Qullamaggie's prior 30-100% run filter and
    10/20 EMA trailing exit, and any short side.
    """

    def __init__(self, params: Optional[Dict[str, Any]] = None):
        default_params = {
            "fast_ema": 10,
            "mid_ema": 20,
            "slow_ema": 50,
            "trend_ema": 200,
            "vcp_pivot_window": 10,
            "vcp_atr_compression_ratio": 0.70,  # 5-day ATR / 20-day ATR on the bar before breakout
            "volume_dryup_threshold": 0.85,      # 5-bar avg volume before breakout / 50-day avg volume
            "breakout_volume_ratio": 1.4,        # breakout-bar volume / 50-day avg volume
            "max_off_high_pct": 0.25,            # close must be within 25% of the 52-week high
            "min_above_low_pct": 0.30,           # close must be >= 30% above the 52-week low
            "trend_rising_bars": 20,             # 200 EMA must be rising over this many bars
            "atr_stop_multiplier": 1.8,
        }
        if params:
            default_params.update(params)
        super().__init__(name="ChampionshipPatternBreakout", params=default_params)

    def calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()

        fast_p = self.params["fast_ema"]
        mid_p = self.params["mid_ema"]
        slow_p = self.params["slow_ema"]
        trend_p = self.params["trend_ema"]
        pivot_w = self.params["vcp_pivot_window"]

        # Moving Averages
        df[f"ema_{fast_p}"] = df["close"].ewm(span=fast_p, adjust=False).mean()
        df[f"ema_{mid_p}"] = df["close"].ewm(span=mid_p, adjust=False).mean()
        df[f"ema_{slow_p}"] = df["close"].ewm(span=slow_p, adjust=False).mean()
        df[f"ema_{trend_p}"] = df["close"].ewm(span=trend_p, adjust=False).mean()

        # Volume Profile
        df["vol_sma_50"] = df["volume"].rolling(window=50, min_periods=20).mean()
        df["vol_ratio"] = df["volume"] / df["vol_sma_50"].replace(0, np.nan)

        # ATR (Short 5-day vs Long 20-day for Volatility Contraction measurement)
        high_low = df["high"] - df["low"]
        high_close = (df["high"] - df["close"].shift()).abs()
        low_close = (df["low"] - df["close"].shift()).abs()
        tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)

        df["atr_5"] = tr.rolling(window=5, min_periods=3).mean()
        df["atr_20"] = tr.rolling(window=20, min_periods=10).mean()
        df["atr_ratio"] = df["atr_5"] / df["atr_20"].replace(0, np.nan)

        # Rolling Pivot Highs and Lows (Base Formation)
        df["pivot_high"] = df["high"].shift(1).rolling(window=pivot_w).max()
        df["pivot_low"] = df["low"].shift(1).rolling(window=pivot_w).min()

        # 52-week range for the leadership filter
        df["high_52w"] = df["high"].rolling(window=252, min_periods=120).max()
        df["low_52w"] = df["low"].rolling(window=252, min_periods=120).min()

        # Bollinger Band width (informational)
        bb_mid = df["close"].rolling(20).mean()
        bb_std = df["close"].rolling(20).std()
        df["bb_width"] = (bb_std * 2) / bb_mid.replace(0, np.nan)

        return df

    def _entry_mask(self, d: pd.DataFrame) -> pd.Series:
        """Boolean series: True on every bar where all VCP entry rules hold. NaN inputs evaluate to False."""
        p = self.params
        close = d["close"]
        slow = d[f"ema_{p['slow_ema']}"]
        trend = d[f"ema_{p['trend_ema']}"]

        stage_2 = (close > slow) & (slow > trend) & (trend > trend.shift(p["trend_rising_bars"]))
        leadership = (close >= (1.0 - p["max_off_high_pct"]) * d["high_52w"]) & (
            close >= (1.0 + p["min_above_low_pct"]) * d["low_52w"]
        )
        breakout = (close.shift(1) <= d["pivot_high"]) & (close > d["pivot_high"])
        contraction = d["atr_ratio"].shift(1) <= p["vcp_atr_compression_ratio"]
        dry_up = (d["volume"].shift(1).rolling(5).mean() / d["vol_sma_50"].shift(1).replace(0, np.nan)) <= p[
            "volume_dryup_threshold"
        ]
        surge = d["vol_ratio"] >= p["breakout_volume_ratio"]
        return (stage_2 & leadership & breakout & contraction & dry_up & surge & (d["atr_20"] > 0)).fillna(False)

    def _buy_signal(self, d: pd.DataFrame, i: int, symbol: str) -> Optional[TradeSignal]:
        close = float(d["close"].iloc[i])
        atr_20 = float(d["atr_20"].iloc[i])
        stop_loss = round(close - self.params["atr_stop_multiplier"] * atr_20, 2)
        if stop_loss >= close:
            return None
        ts = d.index[i]
        pivot_high = float(d["pivot_high"].iloc[i])
        return TradeSignal(
            symbol=symbol,
            signal_type=SignalType.BUY,
            entry_price=round(close, 2),
            stop_loss=stop_loss,
            target_price=0.0,  # Open-ended: trailing stop rides the trend
            timestamp=ts if isinstance(ts, datetime) else pd.to_datetime(ts),
            reason=(
                f"VCP breakout (Pivot ₹{pivot_high:.2f}, ATR squeeze {float(d['atr_ratio'].iloc[i - 1]):.2f}, "
                f"Vol {float(d['vol_ratio'].iloc[i]):.1f}x)"
            ),
            metadata={
                "pivot_high": pivot_high,
                "pivot_low": float(d["pivot_low"].iloc[i]),
                "atr": atr_20,
            },
        )

    def _exit_signal(self, d: pd.DataFrame, i: int, symbol: str) -> TradeSignal:
        ts = d.index[i]
        return TradeSignal(
            symbol=symbol,
            signal_type=SignalType.SELL,
            entry_price=round(float(d["close"].iloc[i]), 2),
            stop_loss=0.0,
            target_price=0.0,
            timestamp=ts if isinstance(ts, datetime) else pd.to_datetime(ts),
            reason="Stage 2 Trend Breakdown below 50 EMA",
        )

    def _exit_mask(self, d: pd.DataFrame) -> pd.Series:
        slow = d[f"ema_{self.params['slow_ema']}"]
        return ((d["close"] < slow) & (d["close"].shift(1) >= slow.shift(1))).fillna(False)

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[TradeSignal]:
        if "pivot_high" in df.columns and "high_52w" in df.columns:
            if len(df) < 2:
                return None
            d = df
        else:
            if len(df) < max(self.params["trend_ema"], 60):
                return None
            d = self.calculate_indicators(df)

        last = len(d) - 1
        if bool(self._entry_mask(d).iloc[last]):
            sig = self._buy_signal(d, last, symbol)
            if sig:
                return sig
        if bool(self._exit_mask(d).iloc[last]):
            return self._exit_signal(d, last, symbol)
        return None

    def generate_signals_vectorized(self, df: pd.DataFrame, symbol: str) -> Dict[Any, TradeSignal]:
        """Signals for the whole series; identical rules to `generate_signal`."""
        d = self.calculate_indicators(df) if "high_52w" not in df.columns else df
        if len(d) < 2:
            return {}

        signals: Dict[Any, TradeSignal] = {}
        for i in np.where(self._entry_mask(d).values)[0]:
            if i < 30:
                continue
            sig = self._buy_signal(d, int(i), symbol)
            if sig:
                signals[d.index[i]] = sig

        for i in np.where(self._exit_mask(d).values)[0]:
            if i < 30:
                continue
            if d.index[i] not in signals:
                signals[d.index[i]] = self._exit_signal(d, int(i), symbol)

        return signals
