import pandas as pd
import numpy as np
from typing import Optional, Dict, Any
from datetime import datetime

from src.strategies.base import BaseStrategy, TradeSignal, SignalType
from src.utils.logger import get_logger

logger = get_logger("strategy.relative_strength")


class RelativeStrengthMomentum(BaseStrategy):
    """
    Absolute-momentum trend pullback strategy (long only).

    Buy: close > 200 EMA, 20 EMA > 50 EMA, 63-bar return > `momentum_threshold` %,
    RSI >= `rsi_min`, and close reclaims the 20 EMA after the prior close was at or
    below it. Stop = close - atr_multiplier * ATR. Exit: close crosses below the 50 EMA.

    Note: this is an absolute return filter, not a ranking against the Nifty index.
    """

    def __init__(self, params: Optional[Dict[str, Any]] = None):
        default_params = {
            "fast_ema": 20,
            "slow_ema": 50,
            "trend_ema": 200,
            "momentum_lookback": 63,  # ~3 trading months
            "momentum_threshold": 8.0,  # minimum lookback return, in percent
            "rsi_period": 14,
            "rsi_min": 50.0,
            "atr_multiplier": 2.0,
        }
        if params:
            default_params.update(params)
        super().__init__(name="RelativeStrengthMomentum", params=default_params)

    def calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()

        fast_p = self.params["fast_ema"]
        slow_p = self.params["slow_ema"]
        trend_p = self.params["trend_ema"]
        lookback = self.params["momentum_lookback"]

        df[f"ema_{fast_p}"] = df["close"].ewm(span=fast_p, adjust=False).mean()
        df[f"ema_{slow_p}"] = df["close"].ewm(span=slow_p, adjust=False).mean()
        df[f"ema_{trend_p}"] = df["close"].ewm(span=trend_p, adjust=False).mean()

        # Multi-month Rate of Change (Momentum)
        df["momentum_score"] = (df["close"] / df["close"].shift(lookback) - 1.0) * 100.0

        # RSI
        rsi_p = self.params["rsi_period"]
        delta = df["close"].diff()
        gain = (delta.where(delta > 0, 0.0)).ewm(alpha=1 / rsi_p, adjust=False).mean()
        loss = (-delta.where(delta < 0, 0.0)).ewm(alpha=1 / rsi_p, adjust=False).mean()
        rs = gain / loss.replace(0, np.nan)
        df["rsi"] = 100 - (100 / (1 + rs))
        df["rsi"] = df["rsi"].fillna(50.0)

        # ATR
        high_low = df["high"] - df["low"]
        high_close = (df["high"] - df["close"].shift()).abs()
        low_close = (df["low"] - df["close"].shift()).abs()
        tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        df["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()

        return df

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[TradeSignal]:
        if "momentum_score" in df.columns:
            if len(df) < 2:
                return None
            df_ind = df
        else:
            min_bars = max(self.params["trend_ema"], 100)
            if len(df) < min_bars:
                return None
            df_ind = self.calculate_indicators(df)
        latest = df_ind.iloc[-1]
        prev = df_ind.iloc[-2]

        fast_ema = latest[f"ema_{self.params['fast_ema']}"]
        slow_ema = latest[f"ema_{self.params['slow_ema']}"]
        trend_ema = latest[f"ema_{self.params['trend_ema']}"]
        close = latest["close"]
        rsi = latest["rsi"]
        atr = latest["atr"]
        mom_score = latest["momentum_score"]

        prev_close = prev["close"]
        prev_fast_ema = prev[f"ema_{self.params['fast_ema']}"]

        timestamp = latest.name if isinstance(latest.name, datetime) else datetime.now()

        # Buy condition: uptrend, lookback return above threshold, reclaiming the 20 EMA
        if close > trend_ema and fast_ema > slow_ema and mom_score > self.params["momentum_threshold"] and rsi >= self.params["rsi_min"]:
            if prev_close <= prev_fast_ema and close > fast_ema and atr > 0:
                stop_loss = round(close - (self.params["atr_multiplier"] * atr), 2)
                return TradeSignal(
                    symbol=symbol,
                    signal_type=SignalType.BUY,
                    entry_price=round(close, 2),
                    stop_loss=stop_loss,
                    target_price=0.0,  # Open ended trend-riding
                    timestamp=timestamp,
                    reason=f"High-Alpha RS Momentum (+{mom_score:.1f}% 3M, RSI={rsi:.1f})",
                )

        # Sell condition: Breaks below 50 EMA or momentum reverses
        if close < slow_ema and prev_close >= prev[f"ema_{self.params['slow_ema']}"]:
            return TradeSignal(
                symbol=symbol,
                signal_type=SignalType.SELL,
                entry_price=round(close, 2),
                stop_loss=0.0,
                target_price=0.0,
                timestamp=timestamp,
                reason="Trend Breakdown below 50 EMA",
            )

        return None

    def generate_signals_vectorized(self, df: pd.DataFrame, symbol: str) -> Dict[Any, TradeSignal]:
        fast_p = self.params["fast_ema"]
        slow_p = self.params["slow_ema"]
        trend_p = self.params["trend_ema"]

        df_ind = self.calculate_indicators(df) if "momentum_score" not in df.columns else df
        if len(df_ind) < 2:
            return {}

        close = df_ind["close"].values
        prev_close = df_ind["close"].shift(1).values
        fast_ema = df_ind[f"ema_{fast_p}"].values
        prev_fast_ema = df_ind[f"ema_{fast_p}"].shift(1).values
        slow_ema = df_ind[f"ema_{slow_p}"].values
        prev_slow_ema = df_ind[f"ema_{slow_p}"].shift(1).values
        trend_ema = df_ind[f"ema_{trend_p}"].values
        mom_score = df_ind["momentum_score"].values
        rsi = df_ind["rsi"].values
        atr = df_ind["atr"].values
        timestamps = df_ind.index

        is_uptrend = (close > trend_ema) & (fast_ema > slow_ema) & (mom_score > self.params["momentum_threshold"]) & (rsi >= self.params["rsi_min"])
        is_breakout = (prev_close <= prev_fast_ema) & (close > fast_ema)
        buy_mask = is_uptrend & is_breakout & (atr > 0)

        is_trend_exit = (close < slow_ema) & (prev_close >= prev_slow_ema)

        signals = {}
        for i in np.where(buy_mask)[0]:
            if i < 30:
                continue
            c_val = float(close[i])
            a_val = float(atr[i])
            sl = round(c_val - (self.params["atr_multiplier"] * a_val), 2)
            dt = timestamps[i]
            signals[dt] = TradeSignal(
                symbol=symbol,
                signal_type=SignalType.BUY,
                entry_price=round(c_val, 2),
                stop_loss=sl,
                target_price=0.0,
                timestamp=dt if isinstance(dt, datetime) else pd.to_datetime(dt),
                reason=f"High-Alpha RS Momentum (+{mom_score[i]:.1f}% 3M, RSI={rsi[i]:.1f})",
            )

        for i in np.where(is_trend_exit)[0]:
            if i < 30:
                continue
            c_val = float(close[i])
            dt = timestamps[i]
            signals[dt] = TradeSignal(
                symbol=symbol,
                signal_type=SignalType.SELL,
                entry_price=round(c_val, 2),
                stop_loss=0.0,
                target_price=0.0,
                timestamp=dt if isinstance(dt, datetime) else pd.to_datetime(dt),
                reason="Trend Breakdown below 50 EMA",
            )

        return signals
