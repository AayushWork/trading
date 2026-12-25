import os
import urllib.request
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta
from pathlib import Path
import pandas as pd

from src.strategies.base import BaseStrategy, TradeSignal, SignalType
from src.strategies.ema_momentum import EMAMomentumBreakout
from src.data.historical import HistoricalDataManager
from src.utils.logger import get_logger

logger = get_logger("screener")

# Presets by Category
NIFTY_50_BLUECHIPS = [
    "RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK",
    "ITC", "LT", "SBIN", "BHARTIARTL", "KOTAKBANK",
    "HINDUNILVR", "AXISBANK", "ASIANPAINT", "MARUTI",
    "SUNPHARMA", "NTPC", "POWERGRID", "M&M", "ADANIENT", "ULTRACEMCO"
]

NIFTY_500_MOMENTUM_GROWTH = [
    "TRENT", "DIXON", "POLYCAB", "PERSISTENT", "ASTRAL",
    "BEL", "HAL", "SOLARINDS", "TITAN", "BAJFINANCE",
    "CUMMINSIND", "HAVELLS", "COFORGE", "DEEPAKNTR",
    "PIIND", "VOLTAS", "CHOLAFIN", "SUPREMEIND"
]

LIQUID_ETFS = [
    "NIFTYBEES", "JUNIORBEES", "BANKBEES", "ITBEES"
]

DEFAULT_UNIVERSE = NIFTY_500_MOMENTUM_GROWTH + NIFTY_50_BLUECHIPS + LIQUID_ETFS


class StockScreener:
    """Scans and ranks market universe for high-probability setups."""

    def __init__(self, data_manager: Optional[HistoricalDataManager] = None, strategy: Optional[BaseStrategy] = None):
        self.data_mgr = data_manager or HistoricalDataManager()
        self.strategy = strategy or EMAMomentumBreakout()

    @staticmethod
    def get_nifty_500_symbols(cache_file: Optional[Path] = None) -> List[str]:
        """
        Dynamically fetches all 500 official constituents of the Nifty 500 index from NSE.
        Caches locally to avoid unnecessary network latency.
        """
        cache_path = cache_file or (Path(__file__).resolve().parent.parent.parent / "data_cache" / "nifty500_constituents.csv")
        cache_path.parent.mkdir(parents=True, exist_ok=True)

        if cache_path.exists():
            try:
                df = pd.read_csv(cache_path)
                if "Symbol" in df.columns and len(df) >= 100:
                    return df["Symbol"].dropna().unique().tolist()
            except Exception as e:
                logger.debug(f"Error reading cached Nifty 500: {e}")

        # Fetch live from official NSE Index Archives
        url = "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        req = urllib.request.Request(url, headers=headers)

        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                df = pd.read_csv(response)
                if "Symbol" in df.columns:
                    symbols = df["Symbol"].dropna().unique().tolist()
                    df.to_csv(cache_path, index=False)
                    logger.info(f"Dynamically fetched and cached {len(symbols)} Nifty 500 constituents from NSE.")
                    return symbols
        except Exception as e:
            logger.warning(f"Could not reach NSE online index feed: {e}. Using curated default universe.")

        return DEFAULT_UNIVERSE

    def scan_and_generate_signals(
        self,
        symbols: Optional[List[str]] = None,
        lookback_days: int = 400,
    ) -> List[TradeSignal]:
        """Scans the universe and returns actionable BUY TradeSignals."""
        symbols = symbols or DEFAULT_UNIVERSE
        logger.info(f"Scanning {len(symbols)} stocks for actionable signals...")

        to_date = datetime.now()
        from_date = to_date - timedelta(days=lookback_days)
        signals: List[TradeSignal] = []

        for sym in symbols:
            try:
                df = self.data_mgr.get_historical_candles(
                    symbol=sym,
                    instrument_token=0,
                    from_date=from_date,
                    to_date=to_date,
                    interval="day",
                )

                if df.empty or len(df) < 50:
                    continue

                df_ind = self.strategy.calculate_indicators(df)
                signal = self.strategy.generate_signal(df_ind, sym)

                if signal and signal.signal_type == SignalType.BUY:
                    signals.append(signal)
            except Exception as e:
                logger.debug(f"Error evaluating signals for {sym}: {e}")

        return signals

    def scan_universe(
        self,
        symbols: Optional[List[str]] = None,
        lookback_days: int = 400,
    ) -> pd.DataFrame:
        symbols = symbols or DEFAULT_UNIVERSE
        logger.info(f"Scanning {len(symbols)} stocks for trade setups...")

        to_date = datetime.now()
        from_date = to_date - timedelta(days=lookback_days)

        results = []

        for sym in symbols:
            try:
                df = self.data_mgr.get_historical_candles(
                    symbol=sym,
                    instrument_token=0,
                    from_date=from_date,
                    to_date=to_date,
                    interval="day",
                )

                if df.empty or len(df) < 150:
                    continue

                df_ind = self.strategy.calculate_indicators(df)
                latest = df_ind.iloc[-1]

                close = float(latest["close"])
                ema_20 = float(latest["ema_20"]) if "ema_20" in latest else (float(latest["ema_21"]) if "ema_21" in latest else close)
                ema_50 = float(latest["ema_50"]) if "ema_50" in latest else (float(latest["ema_34"]) if "ema_34" in latest else close)
                ema_200 = float(latest["ema_200"]) if "ema_200" in latest else (float(latest["ema_100"]) if "ema_100" in latest else close)
                rsi = float(latest["rsi"]) if "rsi" in latest else 55.0
                atr = float(latest["atr"]) if "atr" in latest else (float(latest["atr_20"]) if "atr_20" in latest else (0.02 * close))

                signal = self.strategy.generate_signal(df_ind, sym)

                if signal and signal.signal_type.value == "BUY":
                    status = "🟢 BUY TRIGGER"
                    sl = signal.stop_loss
                    target = signal.target_price
                    action = "Enter Long (Momentum Breakout)"
                elif close > ema_200 and ema_20 > ema_50 and close >= ema_20:
                    status = "🟡 STRONG UPTREND"
                    sl = round(close - (1.5 * atr), 2)
                    target = round(close + (3.0 * atr), 2)
                    action = "Watch for 20 EMA Bounce"
                elif close > ema_200 and close < ema_20 and close >= ema_50:
                    status = "🟠 PULLBACK IN UPTREND"
                    sl = round(close - (1.5 * atr), 2)
                    target = round(close + (3.0 * atr), 2)
                    action = "Near 50 EMA Support"
                else:
                    status = "⚪ WEAK / AVOID"
                    sl = 0.0
                    target = 0.0
                    action = "Below Key Averages"

                score = 0
                if close > ema_200:
                    score += 30
                if ema_20 > ema_50:
                    score += 25
                if close > ema_20:
                    score += 20
                if 50 <= rsi <= 70:
                    score += 25

                results.append(
                    {
                        "Symbol": sym,
                        "Status": status,
                        "LTP (₹)": round(close, 2),
                        "RSI": round(rsi, 1),
                        "20 EMA (₹)": round(ema_20, 2),
                        "50 EMA (₹)": round(ema_50, 2),
                        "200 EMA (₹)": round(ema_200, 2),
                        "Stop Loss (₹)": f"₹{sl:.2f}" if sl > 0 else "-",
                        "Target (₹)": f"₹{target:.2f}" if target > 0 else "-",
                        "Trend Score": score,
                        "Action Plan": action,
                    }
                )
            except Exception as e:
                logger.debug(f"Error scanning {sym}: {e}")

        res_df = pd.DataFrame(results)
        if not res_df.empty:
            res_df.sort_values(by="Trend Score", ascending=False, inplace=True)
            res_df.reset_index(drop=True, inplace=True)

        return res_df
