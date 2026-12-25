import pytest
from datetime import datetime, timedelta
from pathlib import Path
import pandas as pd
from src.data.historical import HistoricalDataManager

def test_historical_mock_generation(tmp_path):
    mgr = HistoricalDataManager(cache_dir=tmp_path)
    from_dt = datetime(2023, 1, 1)
    to_dt = datetime(2023, 6, 1)
    
    df = mgr.generate_mock_ohlcv("RELIANCE", from_dt, to_dt)
    assert not df.empty
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]
    assert (df["high"] >= df["low"]).all()
    assert (df["volume"] > 0).all()

def test_historical_batch_fetch(tmp_path):
    mgr = HistoricalDataManager(cache_dir=tmp_path)
    from_dt = datetime(2023, 1, 1)
    to_dt = datetime(2023, 3, 1)
    symbols = ["TCS", "INFY", "WIPRO"]
    
    progress_calls = []
    def on_progress(completed, total, sym):
        progress_calls.append((completed, total, sym))
        
    results = mgr.get_multi_decade_batch(
        symbols=symbols,
        from_date=from_dt,
        to_date=to_dt,
        use_cache=True,
        max_workers=3,
        progress_callback=on_progress,
    )
    
    assert len(results) == 3
    for sym in symbols:
        assert sym in results
        assert isinstance(results[sym], pd.DataFrame)
        assert not results[sym].empty
    assert len(progress_calls) == 3

def test_incremental_delta_caching(tmp_path):
    mgr = HistoricalDataManager(cache_dir=tmp_path)
    
    # 1. Create initial cache file (e.g. up to 2023-01-10)
    sym = "TRENT"
    dates_1 = pd.date_range("2023-01-01", "2023-01-10", freq="D")
    df_1 = pd.DataFrame(
        {"open": 100.0, "high": 105.0, "low": 99.0, "close": 102.0, "volume": 1000},
        index=dates_1
    )
    df_1.index.name = "date"
    cache_file = tmp_path / f"{sym}_historical.csv"
    df_1.to_csv(cache_file)
    
    # 2. Fetch sub-range that already exists -> should read directly from cache without download
    res_sub = mgr.get_multi_decade_data(sym, datetime(2023, 1, 2), datetime(2023, 1, 8), use_cache=True)
    assert len(res_sub) == 7
    assert res_sub.index.min() == pd.Timestamp("2023-01-02")
    assert res_sub.index.max() == pd.Timestamp("2023-01-08")

def test_legacy_cache_migration(tmp_path):
    mgr = HistoricalDataManager(cache_dir=tmp_path)
    sym = "DIXON"
    legacy_file = tmp_path / f"{sym}_yf_20000101_20261225.csv"
    
    dates = pd.date_range("2020-01-01", "2026-12-25", freq="B")
    df = pd.DataFrame(
        {"open": 500.0, "high": 510.0, "low": 490.0, "close": 505.0, "volume": 50000},
        index=dates
    )
    df.index.name = "date"
    df.to_csv(legacy_file)
    
    # Fetch data -> should load legacy file and create canonical historical cache
    res = mgr.get_multi_decade_data(sym, datetime(2021, 1, 1), datetime(2026, 12, 25), use_cache=True)
    assert not res.empty
    canonical_file = tmp_path / f"{sym}_historical.csv"
    assert canonical_file.exists()
