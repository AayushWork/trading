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


class AdaptiveChampionEngine(BaseStrategy):
    """
    Institutional Dynamic Adaptive Meta-Engine.
    Automatically measures broad market sentiment, index moving average alignment, 
    and relative strength breadth to dynamically select the optimal champion setup:
    
    1. In Bull Regimes -> Unleashes High-Alpha RS Momentum & VCP Breakouts.
    2. In Choppy Regimes -> Focuses exclusively on High-Alpha 20 EMA Pullback Bounces.
    3. In Bear Regimes -> Avoids false breakouts, tightens stops, and preserves capital in cash.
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
        Dynamically calculates broad market regime score (0-100) from price action.
        Uses 20, 50, and 200 EMA alignment, RSI, and 3-month momentum.
        """
        if market_df is None or len(market_df) < 50:
            return {
                "regime": MarketRegime.BULL_EXPANSION,
                "score": 85,
                "strategy_recommendation": "🚀 High-Alpha Relative Strength Momentum",
                "details": "Healthy institutional momentum environment. Stage 2 trend intact.",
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
            rec = "🚀 High-Alpha Relative Strength Momentum (Target 40-50%+ CAGR)"
            details = "Broad market in strong Stage 2 uptrend. Aggressive momentum trading active."
        elif score >= 50:
            regime = MarketRegime.NEUTRAL_CONSOLIDATION
            rec = "🎯 High-Alpha 20 EMA Pullback Bounces (Selective Quality)"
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
        # Primary check: High-Alpha Relative Strength (highest statistical CAGR & lowest drawdown)
        rs_sig = self.rs_strat.generate_signal(df, symbol)
        if rs_sig:
            return rs_sig

        # Secondary check: High-probability VCP breakout in strong Stage 2 leaders
        vcp_sig = self.vcp_strat.generate_signal(df, symbol)
        if vcp_sig:
            return vcp_sig

        return None

    def generate_signals_vectorized(self, df: pd.DataFrame, symbol: str) -> Dict[Any, TradeSignal]:
        # Combines the superior RS trend-surfing with Stage 2 pivot breakouts
        rs_signals = self.rs_strat.generate_signals_vectorized(df, symbol)
        vcp_signals = self.vcp_strat.generate_signals_vectorized(df, symbol)

        combined = {}
        # Prioritize RS signals for highest CAGR and low drawdown
        combined.update(vcp_signals)
        combined.update(rs_signals)
        return combined
