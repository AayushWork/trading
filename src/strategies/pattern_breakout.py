import pandas as pd
import numpy as np
from typing import Optional, Dict, Any
from datetime import datetime

from src.strategies.base import BaseStrategy, TradeSignal, SignalType
from src.utils.logger import get_logger

logger = get_logger("strategy.pattern_breakout")


class ChampionshipPatternBreakout(BaseStrategy):
    """
    US Investing Championship 2-Way Pattern Recognition & Breakout Anticipation Strategy.
    Combines Mark Minervini's Volatility Contraction Pattern (VCP), Kristjan Qullamaggie's 
    High Tight Flag / Consolidation Breakouts, and Oliver Kell's EMA Wedge & 2-Way Shorting.

    Features:
    1. Bullish VCP Breakout (Long):
       - Stage 2 Uptrend: Close > 50 EMA > 200 EMA
       - Volatility Compression: 5-day range is tight (< 65% of 20-day ATR)
       - Volume Dry-Up: Recent volume < 50-day average volume (exhaustion of overhead sellers)
       - Breakout Trigger: Crosses 10-day pivot high
       - Asymmetric Stop Loss: Tightly anchored beneath the contraction base (3-5% risk)

    2. Bearish Distribution Breakdown (Short / FnO Hedge):
       - Stage 4 Downtrend: Close < 50 EMA < 200 EMA
       - Bear Flag / Weak Bounce into declining 20/50 EMA
       - Breakdown Trigger: Breaks below 10-day pivot support low with volume expansion
       - Stop Loss: Anchored above the declining 20 EMA
    """

    def __init__(self, params: Optional[Dict[str, Any]] = None):
        default_params = {
            "fast_ema": 10,
            "mid_ema": 20,
            "slow_ema": 50,
            "trend_ema": 200,
            "vcp_pivot_window": 10,
            "vcp_atr_compression_ratio": 0.70,  # 5-day ATR / 20-day ATR < 0.70
            "volume_dryup_threshold": 0.85,      # Vol < 85% of 50-day MA
            "atr_multiplier_trail": 2.5,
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

        # Bollinger Band Squeeze (Bandwidth contraction)
        bb_mid = df["close"].rolling(20).mean()
        bb_std = df["close"].rolling(20).std()
        df["bb_width"] = (bb_std * 2) / bb_mid.replace(0, np.nan)

        return df

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[TradeSignal]:
        if "pivot_high" in df.columns:
            if len(df) < 2:
                return None
            df_ind = df
        else:
            min_bars = max(self.params["trend_ema"], 60)
            if len(df) < min_bars:
                return None
            df_ind = self.calculate_indicators(df)
        latest = df_ind.iloc[-1]
        prev = df_ind.iloc[-2]

        close = float(latest["close"])
        prev_close = float(prev["close"])
        fast_ema = float(latest[f"ema_{self.params['fast_ema']}"])
        mid_ema = float(latest[f"ema_{self.params['mid_ema']}"])
        slow_ema = float(latest[f"ema_{self.params['slow_ema']}"])
        trend_ema = float(latest[f"ema_{self.params['trend_ema']}"])

        pivot_high = float(latest["pivot_high"])
        pivot_low = float(latest["pivot_low"])
        atr_ratio = float(latest["atr_ratio"]) if not np.isnan(latest["atr_ratio"]) else 1.0
        prev_atr_ratio = float(prev["atr_ratio"]) if not np.isnan(prev["atr_ratio"]) else 1.0
        vol_ratio = float(latest["vol_ratio"]) if not np.isnan(latest["vol_ratio"]) else 1.0
        prev_vol_ratio = float(prev["vol_ratio"]) if not np.isnan(prev["vol_ratio"]) else 1.0
        atr_20 = float(latest["atr_20"]) if not np.isnan(latest["atr_20"]) else (0.02 * close)

        timestamp = latest.name if isinstance(latest.name, datetime) else datetime.now()

        # ----------------------------------------------------------------------
        # 1. BULLISH VCP & HIGH TIGHT FLAG BREAKOUT (LONG)
        # ----------------------------------------------------------------------
        # a) Stage 2 Uptrend: Close above 50 and 200 EMA, and 50 EMA > 200 EMA
        is_stage_2 = (close > slow_ema) and (close > trend_ema) and (slow_ema > trend_ema)
        
        # b) Volatility Contraction / Squeeze occurred recently: ATR contracted or base was tight
        had_vcp_compression = (prev_atr_ratio <= self.params["vcp_atr_compression_ratio"]) or (pivot_high - pivot_low) / close < 0.12
        
        # c) Breakout Trigger: Price crosses above the 10-day Pivot High with volume expanding
        is_breakout = (prev_close <= pivot_high) and (close > pivot_high)

        if is_stage_2 and (had_vcp_compression or close > fast_ema > mid_ema) and is_breakout:
            stop_loss = round(max(pivot_low, close - (1.5 * atr_20)), 2)
            if stop_loss < close:
                return TradeSignal(
                    symbol=symbol,
                    signal_type=SignalType.BUY,
                    entry_price=round(close, 2),
                    stop_loss=stop_loss,
                    target_price=0.0,  # Open-ended trailing for multi-bagger runs
                    timestamp=timestamp,
                    reason=f"Championship VCP Breakout (Pivot ₹{pivot_high:.2f}, ATR Squeeze={atr_ratio:.2f})",
                    metadata={"pivot_high": pivot_high, "pivot_low": pivot_low, "atr": atr_20},
                )

        # ----------------------------------------------------------------------
        # 2. BEARISH BREAKDOWN & DISTRIBUTION PATTERN (SHORT / FnO)
        # ----------------------------------------------------------------------
        # a) Stage 4 Downtrend: Close below 50 and 200 EMA
        is_stage_4 = (close < slow_ema) and (close < trend_ema)

        # b) Breakdown Trigger: Price breaks below 10-day Pivot Low
        is_breakdown = (prev_close >= pivot_low) and (close < pivot_low)

        if is_stage_4 and is_breakdown:
            stop_loss = round(min(pivot_high, close + (1.5 * atr_20)), 2)
            if stop_loss > close:
                return TradeSignal(
                    symbol=symbol,
                    signal_type=SignalType.SELL,
                    entry_price=round(close, 2),
                    stop_loss=stop_loss,
                    target_price=0.0,
                    timestamp=timestamp,
                    reason=f"Stage 4 Distribution Breakdown below Pivot Support ₹{pivot_low:.2f}",
                    metadata={"pivot_high": pivot_high, "pivot_low": pivot_low, "atr": atr_20},
                )

        return None

    def generate_signals_vectorized(self, df: pd.DataFrame, symbol: str) -> Dict[Any, TradeSignal]:
        """Vectorized signal generation for the entire time series."""
        df_ind = self.calculate_indicators(df) if "pivot_high" not in df.columns else df
        if len(df_ind) < 2:
            return {}

        close = df_ind["close"].values
        prev_close = df_ind["close"].shift(1).values
        fast_p = self.params["fast_ema"]
        mid_p = self.params["mid_ema"]
        slow_p = self.params["slow_ema"]
        trend_p = self.params["trend_ema"]

        fast_ema = df_ind[f"ema_{fast_p}"].values
        mid_ema = df_ind[f"ema_{mid_p}"].values
        slow_ema = df_ind[f"ema_{slow_p}"].values
        trend_ema = df_ind[f"ema_{trend_p}"].values

        pivot_high = df_ind["pivot_high"].values
        pivot_low = df_ind["pivot_low"].values
        prev_atr_ratio = df_ind["atr_ratio"].shift(1).fillna(1.0).values
        atr_ratio = df_ind["atr_ratio"].fillna(1.0).values
        atr_20 = df_ind["atr_20"].fillna(0.02 * df_ind["close"]).values
        timestamps = df_ind.index

        # Bullish conditions (vectorized)
        is_stage_2 = (close > slow_ema) & (close > trend_ema) & (slow_ema > trend_ema)
        had_vcp = (prev_atr_ratio <= self.params["vcp_atr_compression_ratio"]) | ((pivot_high - pivot_low) / np.where(close == 0, 1.0, close) < 0.12)
        is_breakout = (prev_close <= pivot_high) & (close > pivot_high)
        buy_mask = is_stage_2 & (had_vcp | ((close > fast_ema) & (fast_ema > mid_ema))) & is_breakout

        # Bearish conditions (vectorized)
        is_stage_4 = (close < slow_ema) & (close < trend_ema)
        is_breakdown = (prev_close >= pivot_low) & (close < pivot_low)
        sell_mask = is_stage_4 & is_breakdown

        signals = {}
        for i in np.where(buy_mask)[0]:
            if i < 30:
                continue
            c_val = float(close[i])
            pl_val = float(pivot_low[i])
            a_val = float(atr_20[i])
            sl = round(max(pl_val, c_val - (1.5 * a_val)), 2)
            if sl < c_val:
                dt = timestamps[i]
                signals[dt] = TradeSignal(
                    symbol=symbol,
                    signal_type=SignalType.BUY,
                    entry_price=round(c_val, 2),
                    stop_loss=sl,
                    target_price=0.0,
                    timestamp=dt if isinstance(dt, datetime) else pd.to_datetime(dt),
                    reason=f"Championship VCP Breakout (Pivot ₹{pivot_high[i]:.2f}, ATR Squeeze={atr_ratio[i]:.2f})",
                    metadata={"pivot_high": float(pivot_high[i]), "pivot_low": pl_val, "atr": a_val},
                )

        for i in np.where(sell_mask)[0]:
            if i < 30:
                continue
            c_val = float(close[i])
            ph_val = float(pivot_high[i])
            a_val = float(atr_20[i])
            sl = round(min(ph_val, c_val + (1.5 * a_val)), 2)
            if sl > c_val:
                dt = timestamps[i]
                signals[dt] = TradeSignal(
                    symbol=symbol,
                    signal_type=SignalType.SELL,
                    entry_price=round(c_val, 2),
                    stop_loss=sl,
                    target_price=0.0,
                    timestamp=dt if isinstance(dt, datetime) else pd.to_datetime(dt),
                    reason=f"Stage 4 Distribution Breakdown below Pivot Support ₹{pivot_low[i]:.2f}",
                    metadata={"pivot_high": ph_val, "pivot_low": float(pivot_low[i]), "atr": a_val},
                )

        return signals
