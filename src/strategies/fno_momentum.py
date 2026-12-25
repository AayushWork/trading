import pandas as pd
import numpy as np
from typing import Optional, Dict, Any
from datetime import datetime

from src.strategies.base import BaseStrategy, TradeSignal, SignalType
from src.utils.logger import get_logger

logger = get_logger("strategy.fno_momentum")


class FnODirectionalMomentum(BaseStrategy):
    """
    2-Way Long & Short Index (Nifty/BankNifty) Futures & Options Momentum Strategy.
    Trades both Bull markets (Long) and Bear markets/Crashes (Short).
    """

    def __init__(self, params: Optional[Dict[str, Any]] = None):
        default_params = {
            "fast_ema": 13,
            "slow_ema": 34,
            "trend_ema": 100,
            "rsi_period": 14,
            "rsi_buy": 52.0,
            "rsi_sell": 48.0,
            "atr_period": 14,
            "atr_multiplier": 2.0,
        }
        if params:
            default_params.update(params)
        super().__init__(name="FnODirectionalMomentum", params=default_params)

    def calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()

        fast_p = self.params["fast_ema"]
        slow_p = self.params["slow_ema"]
        trend_p = self.params["trend_ema"]

        df[f"ema_{fast_p}"] = df["close"].ewm(span=fast_p, adjust=False).mean()
        df[f"ema_{slow_p}"] = df["close"].ewm(span=slow_p, adjust=False).mean()
        df[f"ema_{trend_p}"] = df["close"].ewm(span=trend_p, adjust=False).mean()

        # RSI
        rsi_p = self.params["rsi_period"]
        delta = df["close"].diff()
        gain = (delta.where(delta > 0, 0.0)).ewm(alpha=1 / rsi_p, adjust=False).mean()
        loss = (-delta.where(delta < 0, 0.0)).ewm(alpha=1 / rsi_p, adjust=False).mean()
        rs = gain / loss.replace(0, np.nan)
        df["rsi"] = 100 - (100 / (1 + rs))
        df["rsi"] = df["rsi"].fillna(50.0)

        # ATR
        atr_p = self.params["atr_period"]
        high_low = df["high"] - df["low"]
        high_close = (df["high"] - df["close"].shift()).abs()
        low_close = (df["low"] - df["close"].shift()).abs()
        tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        df["atr"] = tr.ewm(alpha=1 / atr_p, adjust=False).mean()

        return df

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[TradeSignal]:
        if f"ema_{self.params['fast_ema']}" in df.columns:
            if len(df) < 2:
                return None
            df_ind = df
        else:
            min_bars = max(self.params["trend_ema"], 40)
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
        prev_slow_ema = prev[f"ema_{self.params['slow_ema']}"]
        prev_close = prev["close"]

        timestamp = latest.name if isinstance(latest.name, datetime) else datetime.now()

        # 1. Bullish LONG Trigger (Bull Market)
        is_bull_cross = (prev_close <= prev_fast_ema) and (close > fast_ema)
        is_bull_trend = (fast_ema > slow_ema) and (close > trend_ema) and (rsi >= self.params["rsi_buy"])

        if is_bull_trend and is_bull_cross and atr > 0:
            stop_loss = round(close - (self.params["atr_multiplier"] * atr), 2)
            return TradeSignal(
                symbol=symbol,
                signal_type=SignalType.BUY,
                entry_price=round(close, 2),
                stop_loss=stop_loss,
                target_price=0.0,  # Open-ended trailing
                timestamp=timestamp,
                reason=f"FnO Long Momentum (EMA {self.params['fast_ema']}/{self.params['slow_ema']}, RSI={rsi:.1f})",
            )

        # 2. Bearish SHORT Trigger / Exit Long (Bear Market / Crash hedge)
        is_bear_cross = (prev_close >= prev_fast_ema) and (close < fast_ema)
        is_bear_trend = (fast_ema < slow_ema) and (close < trend_ema) and (rsi <= self.params["rsi_sell"])

        if is_bear_trend and is_bear_cross and atr > 0:
            stop_loss = round(close + (self.params["atr_multiplier"] * atr), 2)
            return TradeSignal(
                symbol=symbol,
                signal_type=SignalType.SELL,
                entry_price=round(close, 2),
                stop_loss=stop_loss,
                target_price=0.0,
                timestamp=timestamp,
                reason=f"FnO Short / Bearish Exit (EMA breakdown, RSI={rsi:.1f})",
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
        trend_ema = df_ind[f"ema_{trend_p}"].values
        rsi = df_ind["rsi"].values
        atr = df_ind["atr"].values
        timestamps = df_ind.index

        is_bull_cross = (prev_close <= prev_fast_ema) & (close > fast_ema)
        is_bull_trend = (fast_ema > slow_ema) & (close > trend_ema) & (rsi >= self.params["rsi_buy"])
        buy_mask = is_bull_trend & is_bull_cross & (atr > 0)

        is_bear_cross = (prev_close >= prev_fast_ema) & (close < fast_ema)
        is_bear_trend = (fast_ema < slow_ema) & (close < trend_ema) & (rsi <= self.params["rsi_sell"])
        sell_mask = is_bear_trend & is_bear_cross & (atr > 0)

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
                reason=f"FnO Long Momentum (EMA {fast_p}/{slow_p}, RSI={rsi[i]:.1f})",
            )

        for i in np.where(sell_mask)[0]:
            if i < 30:
                continue
            c_val = float(close[i])
            a_val = float(atr[i])
            sl = round(c_val + (self.params["atr_multiplier"] * a_val), 2)
            dt = timestamps[i]
            signals[dt] = TradeSignal(
                symbol=symbol,
                signal_type=SignalType.SELL,
                entry_price=round(c_val, 2),
                stop_loss=sl,
                target_price=0.0,
                timestamp=dt if isinstance(dt, datetime) else pd.to_datetime(dt),
                reason=f"FnO Short / Bearish Exit (EMA breakdown, RSI={rsi[i]:.1f})",
            )

        return signals
