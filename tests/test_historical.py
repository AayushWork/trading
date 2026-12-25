import pytest
from datetime import datetime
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
