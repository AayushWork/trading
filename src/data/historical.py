import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, List, Dict, Any
import numpy as np
import pandas as pd

from src.utils.logger import get_logger

logger = get_logger("data.historical")


class HistoricalDataManager:
    """Manages downloading, caching, and serving historical OHLCV data."""

    def __init__(self, kite_client=None, cache_dir: Optional[Path] = None):
        self.kite = kite_client
        self.cache_dir = cache_dir or (Path(__file__).resolve().parent.parent.parent / "data_cache")
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def get_historical_candles(
        self,
        symbol: str,
        instrument_token: int,
        from_date: datetime,
        to_date: datetime,
        interval: str = "day",
        use_cache: bool = True,
    ) -> pd.DataFrame:
        """Fetches historical candles for an instrument token from Kite Connect or local cache."""
        cache_file = (
            self.cache_dir
            / f"{symbol}_{instrument_token}_{interval}_{from_date.strftime('%Y%m%d')}_{to_date.strftime('%Y%m%d')}.csv"
        )

        if use_cache and cache_file.exists():
            logger.debug(f"Loading {symbol} data from cache: {cache_file.name}")
            df = pd.read_csv(cache_file, parse_dates=["date"], index_col="date")
            return df

        if self.kite is None:
            logger.warning(f"Kite client not connected. Generating mock historical data for {symbol}.")
            return self.generate_mock_ohlcv(symbol, from_date, to_date, interval=interval)

        try:
            logger.info(f"Fetching historical data from Kite for {symbol} ({interval})")
            records = self.kite.historical_data(
                instrument_token=instrument_token,
                from_date=from_date,
                to_date=to_date,
                interval=interval,
            )

            if not records:
                logger.warning(f"No records returned for {symbol} ({instrument_token})")
                return pd.DataFrame()

            df = pd.DataFrame(records)
            df["date"] = pd.to_datetime(df["date"])
            df.set_index("date", inplace=True)
            df.sort_index(inplace=True)

            # Standardize columns
            df = df[["open", "high", "low", "close", "volume"]]

            # Save to cache
            if use_cache:
                df.to_csv(cache_file)

            return df
        except Exception as e:
            logger.error(f"Error fetching historical data for {symbol}: {e}")
            raise

    @staticmethod
    def generate_mock_ohlcv(
        symbol: str,
        from_date: datetime,
        to_date: datetime,
        interval: str = "day",
        initial_price: float = 1000.0,
    ) -> pd.DataFrame:
        """Generates realistic synthetic OHLCV time series data for offline backtesting and testing."""
        if interval == "day":
            dates = pd.date_range(start=from_date, end=to_date, freq="B")  # Business days
        else:
            dates = pd.date_range(start=from_date, end=to_date, freq="15min")

        n = len(dates)
        if n == 0:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])

        # Geometric Brownian Motion with slight upward drift
        np.random.seed(abs(hash(symbol)) % (2**32))
        returns = np.random.normal(0.0005, 0.015, size=n)
        price_path = initial_price * np.exp(np.cumsum(returns))

        open_prices = price_path * (1 + np.random.normal(0, 0.002, size=n))
        close_prices = price_path
        high_prices = np.maximum(open_prices, close_prices) * (1 + np.abs(np.random.normal(0, 0.005, size=n)))
        low_prices = np.minimum(open_prices, close_prices) * (1 - np.abs(np.random.normal(0, 0.005, size=n)))
        volumes = np.random.randint(100000, 2000000, size=n)

        df = pd.DataFrame(
            {
                "open": open_prices.round(2),
                "high": high_prices.round(2),
                "low": low_prices.round(2),
                "close": close_prices.round(2),
                "volume": volumes,
            },
            index=dates,
        )
        df.index.name = "date"
        return df
