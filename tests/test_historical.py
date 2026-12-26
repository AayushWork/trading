from datetime import datetime, timedelta
from unittest import mock

import numpy as np
import pandas as pd
import pytest

from src.data.historical import IST, HistoricalDataManager, last_expected_session


def frame(start, end, base=100.0, step=0.0, freq="B"):
    """Deterministic OHLCV frame with close = base + step * i."""
    idx = pd.date_range(start, end, freq=freq)
    close = base + step * np.arange(len(idx))
    df = pd.DataFrame(
        {"open": close, "high": close * 1.01, "low": close * 0.99, "close": close, "volume": 1000}, index=idx
    )
    df.index.name = "date"
    return df


def write_cache(tmp_path, sym, df):
    df.to_csv(tmp_path / f"{sym}_historical.csv")


def manager(tmp_path, downloader):
    mgr = HistoricalDataManager(cache_dir=tmp_path)
    mgr._download_yf_range = downloader
    return mgr


def no_download(*args, **kwargs):
    raise AssertionError("network download was not expected")


# ------------------------------------------------------------------ pre-existing behaviour
def test_historical_mock_generation(tmp_path):
    mgr = HistoricalDataManager(cache_dir=tmp_path)
    df = mgr.generate_mock_ohlcv("RELIANCE", datetime(2023, 1, 1), datetime(2023, 6, 1))
    assert not df.empty
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]
    assert (df["high"] >= df["low"]).all()
    assert (df["volume"] > 0).all()


def test_historical_batch_fetch_returns_every_symbol_in_input_order(tmp_path):
    calls = []

    def fake_download(ticker, clean_sym, start, end):
        calls.append(clean_sym)
        return frame(start, end - timedelta(days=1), base=100.0)

    mgr = manager(tmp_path, fake_download)
    progress = []
    results = mgr.get_multi_decade_batch(
        symbols=["TCS", "INFY", "WIPRO"],
        from_date=datetime(2023, 1, 2),
        to_date=datetime(2023, 3, 1),
        max_workers=3,
        progress_callback=lambda done, total, sym: progress.append((done, total)),
    )
    assert list(results) == ["TCS", "INFY", "WIPRO"]
    assert all(not df.empty for df in results.values())
    assert len(progress) == 3 and progress[-1] == (3, 3)
    assert sorted(calls) == ["INFY", "TCS", "WIPRO"]


def test_requests_inside_a_complete_cache_do_not_download(tmp_path):
    write_cache(tmp_path, "TRENT", frame("2023-01-02", "2023-01-10", freq="D"))
    mgr = manager(tmp_path, no_download)
    res = mgr.get_multi_decade_data("TRENT", datetime(2023, 1, 2), datetime(2023, 1, 8))
    assert len(res) == 7
    assert res.index.min() == pd.Timestamp("2023-01-02") and res.index.max() == pd.Timestamp("2023-01-08")


# ------------------------------------------------------------------ no fabricated or legacy data
def test_failed_download_returns_empty_not_mock_data(tmp_path):
    mgr = manager(tmp_path, lambda *a, **k: pd.DataFrame())
    res = mgr.get_multi_decade_data("NOSUCH", datetime(2023, 1, 1), datetime(2023, 3, 1))
    assert res.empty
    assert not (tmp_path / "NOSUCH_historical.csv").exists()


def test_batch_omits_symbols_without_data(tmp_path):
    def fake_download(ticker, clean_sym, start, end):
        return frame(start, end - timedelta(days=1)) if clean_sym == "GOOD" else pd.DataFrame()

    mgr = manager(tmp_path, fake_download)
    res = mgr.get_multi_decade_batch(["GOOD", "BAD"], datetime(2023, 1, 2), datetime(2023, 2, 1))
    assert list(res) == ["GOOD"]


def test_legacy_yf_files_are_ignored(tmp_path):
    """Legacy `<SYM>_yf_<start>_<end>.csv` files once truncated/corrupted the canonical cache; they must never be read."""
    legacy = frame("2024-05-15", "2024-12-31", base=999.0)
    legacy.to_csv(tmp_path / "DIXON_yf_20240515_20241231.csv")
    fresh = frame("2023-01-02", "2023-06-30", base=100.0)
    mgr = manager(tmp_path, lambda t, c, s, e: fresh)
    res = mgr.get_multi_decade_data("DIXON", datetime(2023, 1, 2), datetime(2023, 6, 30))
    assert res["close"].iloc[0] == pytest.approx(100.0)
    assert (tmp_path / "DIXON_historical.csv").exists()
    cached = pd.read_csv(tmp_path / "DIXON_historical.csv", index_col=0)
    assert cached["close"].max() < 500


# ------------------------------------------------------------------ freshness, backfill, consistency
def test_stale_cache_is_refreshed_with_a_delta_and_saved(tmp_path):
    today = datetime.now(IST).date()
    session = last_expected_session(datetime.now(IST))
    old_end = (session - pd.Timedelta(days=30)).date()
    write_cache(tmp_path, "TCS", frame(old_end - timedelta(days=260), old_end, base=100.0, step=0.0))
    seen = {}

    def fake_download(ticker, clean_sym, start, end):
        seen["start"] = start
        return frame(start, session, base=100.0)

    mgr = manager(tmp_path, fake_download)
    res = mgr.get_multi_decade_data("TCS", datetime.now() - timedelta(days=200), datetime.now())
    assert "start" in seen  # a delta was requested
    assert res.index.max().date() >= old_end
    saved = pd.read_csv(tmp_path / "TCS_historical.csv", index_col=0, parse_dates=True)
    assert saved.index.max() > pd.Timestamp(old_end)


def test_delta_is_attempted_only_once_per_symbol_per_day(tmp_path):
    session = last_expected_session(datetime.now(IST))
    old_end = (session - pd.Timedelta(days=30)).date()
    write_cache(tmp_path, "TCS", frame(old_end - timedelta(days=260), old_end))
    calls = []

    def fake_download(ticker, clean_sym, start, end):
        calls.append(start)
        return pd.DataFrame()  # holiday / outage: nothing new

    mgr = manager(tmp_path, fake_download)
    for _ in range(3):
        mgr.get_multi_decade_data("TCS", datetime.now() - timedelta(days=200), datetime.now())
    assert len(calls) == 1


def test_inconsistent_delta_from_another_ticker_is_discarded(tmp_path):
    session = last_expected_session(datetime.now(IST))
    old_end = (session - pd.Timedelta(days=10)).date()
    write_cache(tmp_path, "TCS", frame(old_end - timedelta(days=260), old_end, base=3000.0))
    wrong = frame(old_end - timedelta(days=1), session, base=50.0)  # some other ticker's prices

    mgr = manager(tmp_path, lambda *a, **k: wrong)
    res = mgr.get_multi_decade_data("TCS", datetime.now() - timedelta(days=200), datetime.now())
    assert res["close"].min() > 1000
    saved = pd.read_csv(tmp_path / "TCS_historical.csv", index_col=0)
    assert saved["close"].min() > 1000


def test_cache_starting_later_than_requested_is_backfilled(tmp_path):
    session = last_expected_session(datetime.now(IST))
    cached_start = (session - pd.Timedelta(days=100)).date()
    write_cache(tmp_path, "TCS", frame(cached_start, session, base=100.0))
    older = frame(session - pd.Timedelta(days=400), cached_start + timedelta(days=5), base=100.0)
    mgr = manager(tmp_path, lambda t, c, s, e: older)

    res = mgr.get_multi_decade_data("TCS", datetime.now() - timedelta(days=380), datetime.now())
    assert res.index.min() < pd.Timestamp(cached_start) - pd.Timedelta(days=100)
    saved = pd.read_csv(tmp_path / "TCS_historical.csv", index_col=0, parse_dates=True)
    assert saved.index.min() < pd.Timestamp(cached_start)
    assert saved.index.is_unique and saved.index.is_monotonic_increasing


def test_backfill_with_mismatched_prices_is_rejected(tmp_path):
    session = last_expected_session(datetime.now(IST))
    cached_start = (session - pd.Timedelta(days=100)).date()
    write_cache(tmp_path, "TCS", frame(cached_start, session, base=100.0))
    bad_older = frame(session - pd.Timedelta(days=400), cached_start + timedelta(days=5), base=5000.0)
    mgr = manager(tmp_path, lambda t, c, s, e: bad_older)
    mgr.get_multi_decade_data("TCS", datetime.now() - timedelta(days=380), datetime.now())
    saved = pd.read_csv(tmp_path / "TCS_historical.csv", index_col=0, parse_dates=True)
    assert saved.index.min() == pd.Timestamp(cached_start)


def test_backfill_is_not_retried_for_recent_listings(tmp_path):
    session = last_expected_session(datetime.now(IST))
    cached_start = (session - pd.Timedelta(days=100)).date()
    write_cache(tmp_path, "NEWCO", frame(cached_start, session))
    calls = []

    def fake_download(t, c, s, e):
        calls.append(s)
        return pd.DataFrame()

    mgr = manager(tmp_path, fake_download)
    for _ in range(3):
        mgr.get_multi_decade_data("NEWCO", datetime.now() - timedelta(days=380), datetime.now())
    assert len(calls) == 1


def test_delta_is_consistent_cases():
    cached = frame("2024-01-01", "2024-03-01", base=100.0)
    same = cached.copy()
    assert HistoricalDataManager.delta_is_consistent(cached, same)
    dividend_adjusted = cached.copy()
    dividend_adjusted["close"] *= 1.02
    assert HistoricalDataManager.delta_is_consistent(cached, dividend_adjusted)
    other_ticker = cached.copy()
    other_ticker["close"] *= 3.0
    assert not HistoricalDataManager.delta_is_consistent(cached, other_ticker)

    # no overlapping dates -> scale check against the last cached close
    later = frame("2024-03-05", "2024-04-01", base=101.0)
    assert HistoricalDataManager.delta_is_consistent(cached, later)
    later_wrong = frame("2024-03-05", "2024-04-01", base=10.0)
    assert not HistoricalDataManager.delta_is_consistent(cached, later_wrong)


# ------------------------------------------------------------------ incomplete today bar
def test_drop_incomplete_today_removes_open_session_bar_only():
    df = frame("2024-06-03", "2024-06-07")  # Mon..Fri
    during = datetime(2024, 6, 7, 11, 0, tzinfo=IST)
    after = datetime(2024, 6, 7, 16, 30, tzinfo=IST)
    next_day = datetime(2024, 6, 8, 11, 0, tzinfo=IST)
    assert len(HistoricalDataManager.drop_incomplete_today(df, now=during)) == 4
    assert len(HistoricalDataManager.drop_incomplete_today(df, now=after)) == 5
    assert len(HistoricalDataManager.drop_incomplete_today(df, now=next_day)) == 5
    assert HistoricalDataManager.drop_incomplete_today(pd.DataFrame()).empty


def test_last_expected_session_skips_weekends():
    assert last_expected_session(datetime(2026, 12, 26)) == pd.Timestamp("2026-12-25")  # Saturday -> Friday
    assert last_expected_session(datetime(2026, 12, 27)) == pd.Timestamp("2026-12-25")  # Sunday -> Friday
    assert last_expected_session(datetime(2026, 12, 28)) == pd.Timestamp("2026-12-28")


# ------------------------------------------------------------------ sanitising
def test_sanitize_smooths_single_day_spike_and_adjusts_unadjusted_split():
    spike = frame("2024-01-01", "2024-02-29", base=100.0)
    spike.iloc[20, spike.columns.get_loc("close")] = 400.0
    cleaned = HistoricalDataManager.sanitize_price_series(spike)
    assert cleaned["close"].iloc[20] == pytest.approx(100.0, rel=0.05)

    split = frame("2024-01-01", "2024-02-29", base=1000.0)
    split.loc[split.index[30]:, ["open", "high", "low", "close"]] /= 5.0  # 1:5 split, history not adjusted
    cleaned = HistoricalDataManager.sanitize_price_series(split)
    assert cleaned["close"].iloc[0] == pytest.approx(cleaned["close"].iloc[-1], rel=0.01)


def test_sanitize_leaves_short_or_clean_series_alone():
    short = frame("2024-01-01", "2024-01-03")
    assert HistoricalDataManager.sanitize_price_series(short).equals(short)
    clean = frame("2024-01-01", "2024-03-01", base=100.0, step=0.5)
    assert HistoricalDataManager.sanitize_price_series(clean)["close"].equals(clean["close"])
