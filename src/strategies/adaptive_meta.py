import pandas as pd
import numpy as np
from typing import Optional, Dict, Any, List
from datetime import datetime

from src.strategies.base import BaseStrategy, TradeSignal, SignalType
from src.strategies.relative_strength import RelativeStrengthMomentum
from src.strategies.pattern_breakout import ChampionshipPatternBreakout
from src.utils.logger import get_logger

logger = get_logger("strategy.adaptive_meta")


class MarketRegime:
    BULL_EXPANSION = "🟢 BULL EXPANSION (Risk-On / High Momentum)"
    NEUTRAL_CONSOLIDATION = "🟡 RANGE-BOUND (Pullback Bounces Only)"
    BEAR_CORRECTION = "🔴 DEFENSIVE CORRECTION (Preserve Cash)"
    UNKNOWN = "⚪ UNKNOWN (No index data)"


class AdaptiveChampionEngine(BaseStrategy):
    """
    Combines RelativeStrengthMomentum and ChampionshipPatternBreakout.

    A bar's signal is the RS signal if there is one, otherwise the VCP signal. The
    engine does NOT gate signals by market regime; `classify_market_sentiment` is an
    informational index-trend score used by the UI only.
    """

    def __init__(self, params: Optional[Dict[str, Any]] = None):
        default_params = {
            "regime_lookback": 50,
            "rs_strategy": RelativeStrengthMomentum(),
            "vcp_strategy": ChampionshipPatternBreakout(),
        }
        if params:
            default_params.update(params)
        super().__init__(name="AdaptiveChampionEngine", params=default_params)
        self.rs_strat: RelativeStrengthMomentum = self.params["rs_strategy"]
        self.vcp_strat: ChampionshipPatternBreakout = self.params["vcp_strategy"]

    @staticmethod
    def classify_market_sentiment(market_df: Optional[pd.DataFrame] = None) -> Dict[str, Any]:
        """
        Index trend score (0-100) from the 20/50/200 EMA alignment of `market_df["close"]`.
        Returns regime UNKNOWN (score None) when fewer than 50 bars are supplied.
        """
        if market_df is None or len(market_df) < 50:
            return {
                "regime": MarketRegime.UNKNOWN,
                "score": None,
                "strategy_recommendation": "No index data available",
                "details": "Index history is missing or shorter than 50 bars.",
            }

        close = market_df["close"].iloc[-1]
        ema_20 = market_df["close"].ewm(span=20, adjust=False).mean().iloc[-1]
        ema_50 = market_df["close"].ewm(span=50, adjust=False).mean().iloc[-1]
        ema_200 = market_df["close"].ewm(span=200, adjust=False).mean().iloc[-1] if len(market_df) >= 200 else ema_50 * 0.95

        score = 0
        if close > ema_200:
            score += 35
        if ema_20 > ema_50:
            score += 25
        if close > ema_20:
            score += 25
        if close > ema_50:
            score += 15

        if score >= 75:
            regime = MarketRegime.BULL_EXPANSION
            rec = "🚀 Trend strategies (RS Momentum / VCP breakouts)"
            details = "Broad market in strong Stage 2 uptrend. Aggressive momentum trading active."
        elif score >= 50:
            regime = MarketRegime.NEUTRAL_CONSOLIDATION
            rec = "🎯 Selective: pullback entries only"
            details = "Market consolidating sideways. False breakout filter active; buying only strong pullbacks."
        else:
            regime = MarketRegime.BEAR_CORRECTION
            rec = "🛡️ Capital Preservation / Defensive Mode"
            details = "Market below key trend averages. Cash preservation prioritised."

        return {
            "regime": regime,
            "score": score,
            "strategy_recommendation": rec,
            "details": details,
        }

    def calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        df = self.rs_strat.calculate_indicators(df)
        df = self.vcp_strat.calculate_indicators(df)
        return df

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[TradeSignal]:
        # Primary check: relative-strength pullback
        rs_sig = self.rs_strat.generate_signal(df, symbol)
        if rs_sig:
            return rs_sig

        # Secondary check: VCP breakout
        vcp_sig = self.vcp_strat.generate_signal(df, symbol)
        if vcp_sig:
            return vcp_sig

        return None

    def generate_signals_vectorized(self, df: pd.DataFrame, symbol: str) -> Dict[Any, TradeSignal]:
        # RS signals take precedence over VCP signals on the same bar
        rs_signals = self.rs_strat.generate_signals_vectorized(df, symbol)
        vcp_signals = self.vcp_strat.generate_signals_vectorized(df, symbol)

        combined = {}
        combined.update(vcp_signals)
        combined.update(rs_signals)
        return combined
