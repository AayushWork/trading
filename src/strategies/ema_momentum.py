import pandas as pd
import numpy as np
from typing import Optional, Dict, Any
from datetime import datetime

from src.strategies.base import BaseStrategy, TradeSignal, SignalType
from src.utils.logger import get_logger

logger = get_logger("strategy.ema_momentum")


class EMAMomentumBreakout(BaseStrategy):
    """
    Enhanced Multi-Decade Momentum & Trend-Riding Strategy
    Rules:
    - Long Regime: Close > 200 EMA & 20 EMA > 50 EMA
    - Momentum Trigger: Close crosses above 20 EMA with RSI in [50, 75]
    - Initial Stop Loss: Entry - (ATR_multiplier * ATR)
    - Exit Mode:
        - "trailing" (Default / Trend-Riding): Ride multi-month trends until close drops below 50 EMA or 20 EMA
        - "fixed_target": Exit at fixed Reward:Risk ratio
    """

    def __init__(self, params: Optional[Dict[str, Any]] = None):
        default_params = {
            "fast_ema": 20,
            "slow_ema": 50,
            "trend_ema": 200,
            "rsi_period": 14,
            "rsi_min": 50.0,
            "rsi_max": 75.0,
            "atr_period": 14,
            "atr_multiplier_sl": 1.5,
            "exit_mode": "trailing",  # "trailing" or "fixed_target"
            "reward_risk_ratio": 2.0,
        }
        if params:
            default_params.update(params)
        super().__init__(name="EMAMomentumBreakout", params=default_params)

    def calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Calculates EMAs, RSI, and ATR directly using pandas."""
        df = df.copy()

        # EMAs
        fast_p = self.params["fast_ema"]
        slow_p = self.params["slow_ema"]
        trend_p = self.params["trend_ema"]

        df[f"ema_{fast_p}"] = df["close"].ewm(span=fast_p, adjust=False).mean()
        df[f"ema_{slow_p}"] = df["close"].ewm(span=slow_p, adjust=False).mean()
        df[f"ema_{trend_p}"] = df["close"].ewm(span=trend_p, adjust=False).mean()

        # RSI calculation
        rsi_p = self.params["rsi_period"]
        delta = df["close"].diff()
        gain = (delta.where(delta > 0, 0.0)).ewm(alpha=1 / rsi_p, adjust=False).mean()
        loss = (-delta.where(delta < 0, 0.0)).ewm(alpha=1 / rsi_p, adjust=False).mean()
        rs = gain / loss.replace(0, np.nan)
        df["rsi"] = 100 - (100 / (1 + rs))
        df["rsi"] = df["rsi"].fillna(50.0)

        # ATR calculation
        atr_p = self.params["atr_period"]
        high_low = df["high"] - df["low"]
        high_close = (df["high"] - df["close"].shift()).abs()
        low_close = (df["low"] - df["close"].shift()).abs()
        tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        df["atr"] = tr.ewm(alpha=1 / atr_p, adjust=False).mean()

        return df

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[TradeSignal]:
        """Generates signal for the latest bar in the dataframe."""
        if f"ema_{self.params['fast_ema']}" in df.columns:
            if len(df) < 2:
                return None
            df_ind = df
        else:
            min_bars = max(self.params["trend_ema"], 50)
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

        prev_fast_ema = prev[f"ema_{self.params['fast_ema']}"]
        prev_close = prev["close"]

        # 1. Bullish Buy Conditions:
        # a) Major uptrend: Close > 200 EMA and 20 EMA > 50 EMA
        # b) Trigger: Close crosses above 20 EMA or bounces off 20/50 EMA
        # c) Healthy momentum: 50 <= RSI <= 75
        is_uptrend = (close > trend_ema) and (fast_ema > slow_ema)
        is_ema_crossover = (prev_close <= prev_fast_ema) and (close > fast_ema)
        is_rsi_valid = self.params["rsi_min"] <= rsi <= self.params["rsi_max"]

        if is_uptrend and is_ema_crossover and is_rsi_valid and atr > 0:
            stop_loss = round(close - (self.params["atr_multiplier_sl"] * atr), 2)
            risk = close - stop_loss
            if risk > 0:
                if self.params.get("exit_mode") == "fixed_target":
                    target_price = round(close + (self.params["reward_risk_ratio"] * risk), 2)
                else:
                    # In trailing mode, do not cap winners at a fixed target
                    target_price = 0.0

                timestamp = latest.name if isinstance(latest.name, datetime) else datetime.now()
                return TradeSignal(
                    symbol=symbol,
                    signal_type=SignalType.BUY,
                    entry_price=round(close, 2),
                    stop_loss=stop_loss,
                    target_price=target_price,
                    timestamp=timestamp,
                    reason=f"Bullish Momentum ({self.params['fast_ema']}/{self.params['slow_ema']} EMA, RSI={rsi:.1f})",
                    metadata={"rsi": float(rsi), "atr": float(atr), "fast_ema": float(fast_ema)},
                )

        # 2. Bearish Exit Condition: Close drops below Slow EMA (50 EMA)
        if close < slow_ema and prev_close >= prev[f"ema_{self.params['slow_ema']}"]:
            timestamp = latest.name if isinstance(latest.name, datetime) else datetime.now()
            return TradeSignal(
                symbol=symbol,
                signal_type=SignalType.SELL,
                entry_price=round(close, 2),
                stop_loss=0.0,
                target_price=0.0,
                timestamp=timestamp,
                reason=f"Trend Exit (Closed below {self.params['slow_ema']} EMA)",
            )

        return None

    def generate_signals_vectorized(self, df: pd.DataFrame, symbol: str) -> Dict[Any, TradeSignal]:
        fast_p = self.params["fast_ema"]
        slow_p = self.params["slow_ema"]
        trend_p = self.params["trend_ema"]

        df_ind = self.calculate_indicators(df) if f"ema_{fast_p}" not in df.columns else df
        if len(df_ind) < 2:
            return {}

        close = df_ind["close"].values
        prev_close = df_ind["close"].shift(1).values
        fast_ema = df_ind[f"ema_{fast_p}"].values
        prev_fast_ema = df_ind[f"ema_{fast_p}"].shift(1).values
        slow_ema = df_ind[f"ema_{slow_p}"].values
        prev_slow_ema = df_ind[f"ema_{slow_p}"].shift(1).values
        trend_ema = df_ind[f"ema_{trend_p}"].values
        rsi = df_ind["rsi"].values
        atr = df_ind["atr"].values
        timestamps = df_ind.index

        is_uptrend = (close > trend_ema) & (fast_ema > slow_ema)
        is_ema_crossover = (prev_close <= prev_fast_ema) & (close > fast_ema)
        is_rsi_valid = (rsi >= self.params["rsi_min"]) & (rsi <= self.params["rsi_max"])
        buy_mask = is_uptrend & is_ema_crossover & is_rsi_valid & (atr > 0)

        is_trend_exit = (close < slow_ema) & (prev_close >= prev_slow_ema)

        signals = {}
        for i in np.where(buy_mask)[0]:
            if i < 30:
                continue
            c_val = float(close[i])
            a_val = float(atr[i])
            sl = round(c_val - (self.params["atr_multiplier_sl"] * a_val), 2)
            risk = c_val - sl
            if risk > 0:
                target = round(c_val + (self.params["reward_risk_ratio"] * risk), 2) if self.params.get("exit_mode") == "fixed_target" else 0.0
                dt = timestamps[i]
                signals[dt] = TradeSignal(
                    symbol=symbol,
                    signal_type=SignalType.BUY,
                    entry_price=round(c_val, 2),
                    stop_loss=sl,
                    target_price=target,
                    timestamp=dt if isinstance(dt, datetime) else pd.to_datetime(dt),
                    reason=f"Bullish Momentum ({fast_p}/{slow_p} EMA, RSI={rsi[i]:.1f})",
                    metadata={"rsi": float(rsi[i]), "atr": a_val, "fast_ema": float(fast_ema[i])},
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
                reason=f"Trend Exit (Closed below {slow_p} EMA)",
            )

        return signals
