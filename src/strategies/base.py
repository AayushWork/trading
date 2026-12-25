from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Dict, Any, List
import pandas as pd
from datetime import datetime


class SignalType(Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


@dataclass
class TradeSignal:
    symbol: str
    signal_type: SignalType
    entry_price: float
    stop_loss: float
    target_price: float
    timestamp: datetime
    reason: str = ""
    metadata: Optional[Dict[str, Any]] = None


class BaseStrategy(ABC):
    """Abstract Base Class for all trading strategies."""

    def __init__(self, name: str, params: Optional[Dict[str, Any]] = None):
        self.name = name
        self.params = params or {}

    @abstractmethod
    def calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Computes technical indicators and appends them to the OHLCV DataFrame."""
        pass

    @abstractmethod
    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[TradeSignal]:
        """Generates a BUY/SELL/HOLD signal based on the latest candle data."""
        pass

    def generate_signals_vectorized(self, df: pd.DataFrame, symbol: str) -> Dict[Any, TradeSignal]:
        """
        Vectorized/batch signal generator for the entire time series.
        Subclasses should override this for O(1) vectorized signal indexing.
        """
        df_ind = self.calculate_indicators(df)
        signals = {}
        for i in range(30, len(df_ind)):
            sig = self.generate_signal(df_ind.iloc[i - 1 : i + 1], symbol)
            if sig:
                signals[df_ind.index[i]] = sig
        return signals
