import os
from datetime import datetime, time as dtime, timedelta
from pathlib import Path
from typing import Optional, List, Dict, Any
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd

try:
    import yfinance as yf
except ImportError:
    yf = None

from src.utils.logger import get_logger

logger = get_logger("data.historical")


IST = ZoneInfo("Asia/Kolkata")
MARKET_CLOSE = dtime(15, 45)  # NSE closes 15:30; leave time for the final daily bar to settle


def last_expected_session(today: datetime) -> pd.Timestamp:
    """Most recent weekday on or before `today` (exchange holidays are unknown, so this may be a holiday)."""
    day = pd.Timestamp(today.date())
    while day.weekday() >= 5:
        day -= pd.Timedelta(days=1)
    return day


class HistoricalDataManager:
    """
    Manages downloading, caching, and serving historical daily OHLCV data (Yahoo Finance, split/dividend adjusted).

    Data is never fabricated: if a download fails the symbol is simply missing from the result.
    `generate_mock_ohlcv` exists only for tests and offline experiments and is never used as a fallback.
    """

    def __init__(self, kite_client=None, cache_dir: Optional[Path] = None):
        self.kite = kite_client
        self.cache_dir = cache_dir or (Path(__file__).resolve().parent.parent.parent / "data_cache")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._delta_checked: Dict[str, Any] = {}  # symbol -> date of the last delta attempt (limits network churn)
        self._backfill_checked: Dict[str, Any] = {}  # symbol -> date of the last attempt to extend history backwards

    @staticmethod
    def drop_incomplete_today(df: pd.DataFrame, now: Optional[datetime] = None) -> pd.DataFrame:
        """Removes today's bar while the market is still open, so signals never use a half-formed candle."""
        if df is None or df.empty:
            return df
        now = now or datetime.now(IST)
        if df.index.max().date() == now.date() and now.time() < MARKET_CLOSE:
            return df.iloc[:-1]
        return df

    @staticmethod
    def sanitize_price_series(df: pd.DataFrame) -> pd.DataFrame:
        """Sanitizes price series by smoothing 1-day needle glitches and back-adjusting unadjusted historical stock splits."""
        if df is None or len(df) < 5 or "close" not in df.columns:
            return df
        df = df.copy()
        close = df["close"].astype(float).values

        # 1. Clean single-day needle spikes (e.g. 1-day exchange data error that immediately reverts next day)
        for i in range(1, len(close) - 1):
            prev_c = close[i - 1]
            curr_c = close[i]
            next_c = close[i + 1]
            if prev_c > 0 and next_c > 0:
                if (curr_c > 2.0 * prev_c and curr_c > 2.0 * next_c) or (curr_c < 0.5 * prev_c and curr_c < 0.5 * next_c):
                    if abs(prev_c - next_c) / min(prev_c, next_c) < 0.5:
                        scale = (prev_c + next_c) / (2.0 * curr_c)
                        for col in ["open", "high", "low", "close"]:
                            if col in df.columns:
                                df.iloc[i, df.columns.get_loc(col)] *= scale

        # 2. Backward split & scale adjustment (align older historical prices to current scale)
        close = df["close"].astype(float).values
        for i in range(len(close) - 1, 0, -1):
            curr_c = close[i]
            prev_c = close[i - 1]
            if prev_c > 0 and curr_c > 0:
                ratio = curr_c / prev_c
                if ratio > 2.2 or ratio < 0.45:
                    for col in ["open", "high", "low", "close"]:
                        if col in df.columns:
                            df.iloc[:i, df.columns.get_loc(col)] *= ratio
                    close[:i] *= ratio

        return df

    @staticmethod
    def delta_is_consistent(cached: pd.DataFrame, delta: pd.DataFrame, tolerance: float = 0.05) -> bool:
        """
        True if freshly downloaded bars agree with the cache on the dates they share (median close within
        `tolerance`, which absorbs dividend re-adjustment). Without overlap, falls back to a scale check.
        """
        overlap = cached.index.intersection(delta.index)
        if len(overlap) > 0:
            old = cached.loc[overlap, "close"].astype(float)
            new = delta.loc[overlap, "close"].astype(float)
            rel = ((new - old).abs() / old.replace(0, np.nan)).dropna()
            return bool(len(rel) == 0 or rel.median() <= tolerance)
        last_cached = float(cached["close"].iloc[-1])
        first_delta = float(delta["close"].iloc[0])
        return not (last_cached > 0 and (first_delta / last_cached < 0.35 or first_delta / last_cached > 3.0))

    def _download_yf_range(self, ticker: str, clean_sym: str, start_dt: datetime, end_dt: datetime) -> pd.DataFrame:
        """Internal helper to download and format OHLCV data from Yahoo Finance."""
        if yf is None:
            logger.error("yfinance is not installed; cannot download market data.")
            return pd.DataFrame()
        try:
            # Ticker.history is used instead of yf.download: download() shares module-level state between
            # threads, so concurrent calls were observed returning another ticker's prices.
            raw_df = yf.Ticker(ticker).history(
                start=start_dt.strftime("%Y-%m-%d"),
                end=end_dt.strftime("%Y-%m-%d"),
                auto_adjust=True,  # Adjust for splits and dividends
            )
            if raw_df is None or raw_df.empty:
                return pd.DataFrame()

            # Flatten MultiIndex columns if present (yfinance v0.2.38+)
            if isinstance(raw_df.columns, pd.MultiIndex):
                raw_df.columns = [col[0].lower() for col in raw_df.columns]
            else:
                raw_df.columns = [str(c).lower() for c in raw_df.columns]

            if not all(col in raw_df.columns for col in ["open", "high", "low", "close"]):
                return pd.DataFrame()

            if "volume" not in raw_df.columns:
                raw_df["volume"] = 0

            df = raw_df[["open", "high", "low", "close", "volume"]].copy()
            df.index = pd.to_datetime(df.index)
            if df.index.tz is not None:
                df.index = df.index.tz_localize(None)
            df.index.name = "date"
            df = df.iloc[~df.index.duplicated(keep="last")].sort_index()
            df.dropna(inplace=True)
            return df
        except Exception as e:
            logger.warning(f"Error downloading {ticker} from Yahoo Finance: {e}")
            return pd.DataFrame()

    def get_multi_decade_data(
        self,
        symbol: str,
        from_date: datetime,
        to_date: datetime,
        exchange_suffix: str = ".NS",
        use_cache: bool = True,
    ) -> pd.DataFrame:
        """
        Fetches 10-30+ years of adjusted historical data via Yahoo Finance with smart incremental delta caching.
        If cached data exists up to recent dates, only missing delta dates are fetched and merged into local cache.
        """
        clean_sym = symbol.replace(".NS", "").replace(".BO", "").strip()
        ticker = f"{clean_sym}{exchange_suffix}" if not clean_sym.startswith("^") else clean_sym

        cache_file = self.cache_dir / f"{clean_sym}_historical.csv"

        df = pd.DataFrame()
        if use_cache:
            # Canonical cache file only. (Legacy `<SYM>_yf_<start>_<end>.csv` files are ignored: they were written by
            # the old threaded downloader, and picking one by name silently truncated or corrupted the history.)
            if cache_file.exists():
                try:
                    df = pd.read_csv(cache_file, index_col=0)
                    if not df.empty:
                        df.index = pd.to_datetime(df.index)
                        df = df.iloc[~df.index.duplicated(keep="last")].sort_index()
                except Exception as e:
                    logger.debug(f"Failed reading cache for {clean_sym}: {e}")
                    df = pd.DataFrame()

        # Ensure index is timezone-naive datetime and uniquely indexed
        if not df.empty:
            df.index = pd.to_datetime(df.index)
            if df.index.tz is not None:
                df.index = df.index.tz_localize(None)
            df = df.iloc[~df.index.duplicated(keep="last")].sort_index()

        req_start = pd.to_datetime(from_date)
        req_end = pd.to_datetime(to_date)

        # If we have cached data, check delta needs
        if not df.empty:
            # Backfill: the cache may start later than the requested window (e.g. it was first filled by a short
            # request). Try at most once per symbol per day, since a stock may simply have listed later.
            cached_min = df.index.min()
            today_ist = datetime.now(IST).date()
            if use_cache and req_start < cached_min - timedelta(days=10) and self._backfill_checked.get(clean_sym) != today_ist:
                self._backfill_checked[clean_sym] = today_ist
                older = self._download_yf_range(ticker, clean_sym, req_start, cached_min + timedelta(days=5))
                if not older.empty and self.delta_is_consistent(df, older):
                    df = pd.concat([older[older.index < cached_min], df]).sort_index()
                    try:
                        self.drop_incomplete_today(df).to_csv(cache_file)
                    except Exception:
                        pass

            cached_max = df.index.max()

            # Refresh whenever the cache lacks the most recent session inside the requested window
            # (at most once per symbol per day, so holidays do not cause repeated downloads).
            target_session = min(last_expected_session(datetime.now(IST)), pd.Timestamp(req_end.date()))
            while target_session.weekday() >= 5:
                target_session -= pd.Timedelta(days=1)
            needs_delta = cached_max.date() < target_session.date()
            if needs_delta and use_cache and self._delta_checked.get(clean_sym) == datetime.now(IST).date():
                needs_delta = False
            if needs_delta:
                self._delta_checked[clean_sym] = datetime.now(IST).date()
                try:
                    delta_start = cached_max - timedelta(days=1)
                    delta_df = self._download_yf_range(ticker, clean_sym, delta_start, req_end + timedelta(days=1))
                    if not delta_df.empty:
                        delta_df.index = pd.to_datetime(delta_df.index)
                        if delta_df.index.tz is not None:
                            delta_df.index = delta_df.index.tz_localize(None)
                        if not self.delta_is_consistent(df, delta_df):
                            logger.warning(f"Discarding inconsistent delta for {clean_sym}: it does not match the cached prices.")
                        else:
                            combined = pd.concat([df, delta_df])
                            combined = combined[~combined.index.duplicated(keep="last")].sort_index()
                            df = combined
                            if use_cache:
                                try:
                                    # Never persist a half-formed bar from an open session.
                                    self.drop_incomplete_today(df).to_csv(cache_file)
                                except Exception:
                                    pass
                except Exception as e:
                    logger.debug(f"Delta fetch exception for {clean_sym}: {e}")

            # Sanitize and slice requested range
            df = self.sanitize_price_series(self.drop_incomplete_today(df))
            sub_df = df[(df.index >= req_start) & (df.index <= req_end)].copy()
            if not sub_df.empty:
                sub_df = sub_df[~sub_df.index.duplicated(keep="last")].sort_index()
                return sub_df
            df = df[~df.index.duplicated(keep="last")].sort_index()
            return df.copy()

        # If cache was empty or unusable, download full range
        logger.info(f"Downloading historical data from Yahoo Finance for {ticker} ({from_date.date()} to {to_date.date()})")
        df = self._download_yf_range(ticker, clean_sym, req_start, req_end + timedelta(days=1))

        if df.empty:
            logger.warning(f"No data returned for ticker {ticker}; symbol skipped (no synthetic fallback).")
            return pd.DataFrame()

        df = self.sanitize_price_series(self.drop_incomplete_today(df))
        df = df[~df.index.duplicated(keep="last")].sort_index()
        if use_cache:
            try:
                df.to_csv(cache_file)
            except Exception:
                pass

        sub_df = df[(df.index >= req_start) & (df.index <= req_end)].copy()
        if not sub_df.empty:
            sub_df = sub_df[~sub_df.index.duplicated(keep="last")].sort_index()
            return sub_df
        return df.copy()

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
            try:
                df = self.get_multi_decade_data(
                    symbol=sym,
                    from_date=from_date,
                    to_date=to_date,
                    exchange_suffix=exchange_suffix,
                    use_cache=use_cache,
                )
                if not df.empty:
                    df = df[~df.index.duplicated(keep="last")].sort_index()
                return sym, df
            except Exception as e:
                logger.warning(f"Error fetching data for {sym}: {e}")
                # Fall back to the disk cache only; never to synthetic data.
                clean_s = sym.replace('.NS', '').strip()
                cache_file = self.cache_dir / f"{clean_s}_historical.csv"
                if cache_file.exists():
                    try:
                        cdf = pd.read_csv(cache_file, index_col=0)
                        cdf.index = pd.to_datetime(cdf.index)
                        cdf = cdf[~cdf.index.duplicated(keep="last")].sort_index()
                        sub_cdf = cdf[(cdf.index >= pd.to_datetime(from_date)) & (cdf.index <= pd.to_datetime(to_date))].copy()
                        if not sub_cdf.empty:
                            return sym, sub_cdf
                    except Exception:
                        pass
                return sym, pd.DataFrame()

        raw_results = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(max_workers, total)) as executor:
            future_to_sym = {executor.submit(_fetch_single, sym): sym for sym in symbols}
            for future in concurrent.futures.as_completed(future_to_sym):
                sym = future_to_sym[future]
                completed += 1
                try:
                    sym_res, df = future.result()
                    if not df.empty:
                        raw_results[sym_res] = df
                except Exception as e:
                    logger.warning(f"Error fetching data for {sym}: {e}")

                if progress_callback:
                    try:
                        progress_callback(completed, total, sym)
                    except Exception as e:
                        logger.debug(f"Progress callback error: {e}")

        # Preserve deterministic order matching input symbols
        for sym in symbols:
            if sym in raw_results:
                results[sym] = raw_results[sym]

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
            logger.warning(f"No data source for {symbol} at interval '{interval}' without a Kite token.")
            return pd.DataFrame()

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

        import hashlib
        seed = int(hashlib.md5(symbol.encode("utf-8")).hexdigest()[:8], 16)
        rng = np.random.RandomState(seed % (2**32))
        returns = rng.normal(0.0005, 0.015, size=n)
        price_path = initial_price * np.exp(np.cumsum(returns))

        open_prices = price_path * (1 + rng.normal(0, 0.002, size=n))
        close_prices = price_path
        high_prices = np.maximum(open_prices, close_prices) * (1 + np.abs(rng.normal(0, 0.005, size=n)))
        low_prices = np.minimum(open_prices, close_prices) * (1 - np.abs(rng.normal(0, 0.005, size=n)))
        volumes = rng.randint(100000, 2000000, size=n)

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
