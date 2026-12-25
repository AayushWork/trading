import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, List, Dict, Any
import numpy as np
import pandas as pd

try:
    import yfinance as yf
except ImportError:
    yf = None

from src.utils.logger import get_logger

logger = get_logger("data.historical")


class HistoricalDataManager:
    """Manages downloading, caching, and serving historical OHLCV data from Kite or Yahoo Finance."""

    def __init__(self, kite_client=None, cache_dir: Optional[Path] = None):
        self.kite = kite_client
        self.cache_dir = cache_dir or (Path(__file__).resolve().parent.parent.parent / "data_cache")
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def get_multi_decade_data(
        self,
        symbol: str,
        from_date: datetime,
        to_date: datetime,
        exchange_suffix: str = ".NS",
        use_cache: bool = True,
    ) -> pd.DataFrame:
        """
        Fetches 10-30+ years of adjusted historical data via Yahoo Finance.
        Supports standard NSE tickers (e.g. RELIANCE.NS, TCS.NS, ^NSEI).
        """
        clean_sym = symbol.replace(".NS", "").replace(".BO", "").strip()
        ticker = f"{clean_sym}{exchange_suffix}" if not clean_sym.startswith("^") else clean_sym

        cache_file = (
            self.cache_dir
            / f"{clean_sym}_yf_{from_date.strftime('%Y%m%d')}_{to_date.strftime('%Y%m%d')}.csv"
        )

        if use_cache and cache_file.exists():
            logger.debug(f"Loading {clean_sym} multi-decade data from cache: {cache_file.name}")
            df = pd.read_csv(cache_file, parse_dates=["date"], index_col="date")
            return df

        if yf is None:
            logger.warning("yfinance package not found. Generating mock historical data.")
            return self.generate_mock_ohlcv(clean_sym, from_date, to_date)

        try:
            logger.info(f"Downloading historical data from Yahoo Finance for {ticker} ({from_date.date()} to {to_date.date()})")
            raw_df = yf.download(
                ticker,
                start=from_date.strftime("%Y-%m-%d"),
                end=to_date.strftime("%Y-%m-%d"),
                progress=False,
                auto_adjust=True,  # Adjust for splits and dividends
            )

            if raw_df.empty:
                logger.warning(f"No data returned for ticker {ticker}. Falling back to mock generator.")
                return self.generate_mock_ohlcv(clean_sym, from_date, to_date)

            # Flatten MultiIndex columns if present (yfinance v0.2.38+)
            if isinstance(raw_df.columns, pd.MultiIndex):
                raw_df.columns = [col[0].lower() for col in raw_df.columns]
            else:
                raw_df.columns = [str(c).lower() for c in raw_df.columns]

            df = raw_df[["open", "high", "low", "close", "volume"]].copy()
            df.index = pd.to_datetime(df.index)
            df.index.name = "date"
            df.sort_index(inplace=True)
            df.dropna(inplace=True)

            if use_cache:
                df.to_csv(cache_file)

            return df
        except Exception as e:
            logger.warning(f"Failed to download {ticker} from Yahoo Finance: {e}. Using mock data.")
            return self.generate_mock_ohlcv(clean_sym, from_date, to_date)

    def get_multi_decade_batch(
        self,
        symbols: List[str],
        from_date: datetime,
        to_date: datetime,
        exchange_suffix: str = ".NS",
        use_cache: bool = True,
        max_workers: int = 12,
        progress_callback: Optional[Any] = None,
    ) -> Dict[str, pd.DataFrame]:
        """
        Fetches multi-decade historical data for a list of symbols concurrently.
        Supports optional progress_callback(completed: int, total: int, current_symbol: str).
        """
        import concurrent.futures

        results: Dict[str, pd.DataFrame] = {}
        total = len(symbols)
        if total == 0:
            return results

        completed = 0

        def _fetch_single(sym: str) -> tuple:
            df = self.get_multi_decade_data(
                symbol=sym,
                from_date=from_date,
                to_date=to_date,
                exchange_suffix=exchange_suffix,
                use_cache=use_cache,
            )
            return sym, df

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(max_workers, total)) as executor:
            future_to_sym = {executor.submit(_fetch_single, sym): sym for sym in symbols}
            for future in concurrent.futures.as_completed(future_to_sym):
                sym = future_to_sym[future]
                completed += 1
                try:
                    sym_res, df = future.result()
                    if not df.empty:
                        results[sym_res] = df
                except Exception as e:
                    logger.warning(f"Error fetching data for {sym}: {e}")

                if progress_callback:
                    try:
                        progress_callback(completed, total, sym)
                    except Exception as e:
                        logger.debug(f"Progress callback error: {e}")

        return results

    def get_historical_candles(
        self,
        symbol: str,
        instrument_token: int,
        from_date: datetime,
        to_date: datetime,
        interval: str = "day",
        use_cache: bool = True,
    ) -> pd.DataFrame:
        """Fetches historical candles for an instrument token from Kite Connect, yfinance, or cache."""
        cache_file = (
            self.cache_dir
            / f"{symbol}_{instrument_token}_{interval}_{from_date.strftime('%Y%m%d')}_{to_date.strftime('%Y%m%d')}.csv"
        )

        if use_cache and cache_file.exists():
            logger.debug(f"Loading {symbol} data from cache: {cache_file.name}")
            df = pd.read_csv(cache_file, parse_dates=["date"], index_col="date")
            return df

        if self.kite is None or instrument_token <= 0:
            # When no token or running offline/after-hours, use adjusted Yahoo Finance data
            if interval == "day":
                return self.get_multi_decade_data(symbol, from_date, to_date, use_cache=use_cache)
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
                logger.debug(f"No Kite records for {symbol} ({instrument_token}). Falling back to Yahoo Finance.")
                return self.get_multi_decade_data(symbol, from_date, to_date, use_cache=use_cache)

            df = pd.DataFrame(records)
            df["date"] = pd.to_datetime(df["date"])
            df.set_index("date", inplace=True)
            df.sort_index(inplace=True)
            df = df[["open", "high", "low", "close", "volume"]]

            if use_cache:
                df.to_csv(cache_file)

            return df
        except Exception as e:
            logger.debug(f"Error fetching historical data from Kite for {symbol}: {e}. Falling back to Yahoo Finance.")
            return self.get_multi_decade_data(symbol, from_date, to_date, use_cache=use_cache)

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
