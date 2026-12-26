"""
Audit and repair the local price cache.

Compares the full history of every `data_cache/<SYMBOL>_historical.csv` against a fresh, single-ticker Yahoo
download. If any bar deviates by more than the tolerance, or the cache is missing sessions Yahoo has (stale or
truncated history), the whole file is replaced with the fresh download.
Run it after upgrading from a version that downloaded with `yf.download` in threads (which could write another
ticker's prices into the cache) or that seeded the cache from a short legacy `*_yf_*.csv` file.

    .venv/bin/python scripts/verify_cache.py [--start 2000-01-01] [--tolerance 0.03] [--dry-run]
"""
import argparse
import concurrent.futures
import sys
from pathlib import Path

import pandas as pd
import yfinance as yf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.data.historical import HistoricalDataManager  # noqa: E402

CACHE_DIR = Path(__file__).resolve().parent.parent / "data_cache"


def check(path: Path, start: str, tolerance: float, dry_run: bool):
    sym = path.name.replace("_historical.csv", "")
    ticker = sym if sym.startswith("^") else f"{sym}.NS"
    cached = pd.read_csv(path, index_col=0, parse_dates=True)
    fresh = yf.Ticker(ticker).history(start=start, auto_adjust=True)
    if fresh is None or fresh.empty:
        return sym, "no-data", 0
    fresh.columns = [c.lower() for c in fresh.columns]
    fresh = fresh[["open", "high", "low", "close", "volume"]]
    fresh.index = pd.to_datetime(fresh.index).tz_localize(None).normalize()
    fresh.index.name = cached.index.name or "date"
    fresh = HistoricalDataManager.drop_incomplete_today(fresh)

    overlap = cached.index.intersection(fresh.index)
    rel = (cached.loc[overlap, "close"] - fresh.loc[overlap, "close"]).abs() / fresh.loc[overlap, "close"]
    bad = int((rel > tolerance).sum())
    missing = len(fresh.index.difference(cached.index))  # sessions Yahoo has but the cache lacks
    if bad == 0 and missing == 0:
        return sym, "ok", 0
    if not dry_run:
        fresh.to_csv(path)
    kind = "corrupt" if bad else "incomplete"
    return sym, kind if dry_run else f"{kind}->repaired", bad or missing


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2000-01-01")
    ap.add_argument("--tolerance", type=float, default=0.03)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    files = sorted(CACHE_DIR.glob("*_historical.csv"))
    files = [f for f in files if not f.name.startswith("nifty500_")]
    summary = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futures = {ex.submit(check, f, args.start, args.tolerance, args.dry_run): f for f in files}
        for fut in concurrent.futures.as_completed(futures):
            try:
                sym, status, n = fut.result()
            except Exception as e:  # network or parse failure for one symbol must not stop the audit
                sym, status, n = futures[fut].name, f"error: {e}", 0
            summary.setdefault(status, []).append(sym)
            if status not in ("ok",):
                print(f"{sym}: {status} ({n} bars)", flush=True)
    print({k: len(v) for k, v in summary.items()})


if __name__ == "__main__":
    sys.exit(main())
