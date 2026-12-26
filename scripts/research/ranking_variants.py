"""Compare ranking rules inside the monthly rotation (point-in-time Nifty 500, same costs). Run from repo root with PYTHONPATH=."""
import sys, warnings, json; warnings.filterwarnings("ignore"); sys.path.insert(0, ".")
import numpy as np, pandas as pd
from pathlib import Path
import src.backtest.rotation_backtest as rb
from src.strategies.momentum_rotation import momentum_scores

mem = pd.read_csv("/tmp/study/membership.csv", parse_dates=["valid_from", "valid_to"]); mem = mem[mem.index_name == "Nifty 500"]
feed = {}
for s in sorted(set(mem.symbol)):
    for d in ("data_cache", "/tmp/study/pitcache"):
        f = Path(d) / f"{s}_historical.csv"
        if f.exists():
            df = pd.read_csv(f, index_col=0, parse_dates=True); df.columns = [c.lower() for c in df.columns]; feed[s] = df.loc["2012-01-01":]; break
nifty = pd.read_csv("data_cache/^NSEI_historical.csv", index_col=0, parse_dates=True); nifty.columns = [c.lower() for c in nifty.columns]


def mom(close, lb, skip=21): return close.shift(skip) / close.shift(lb) - 1.0
def vol(close, w=252): return close.pct_change().rolling(w).std() * np.sqrt(252)
def rank(x): return x.rank(axis=1, pct=True)

VARIANTS = {
    "12-1 momentum (current)": lambda c: momentum_scores(c),
    "6-1 momentum": lambda c: mom(c, 126),
    "3-1 momentum": lambda c: mom(c, 63),
    "12-1 / volatility": lambda c: momentum_scores(c) / vol(c),
    "6-1 / volatility": lambda c: mom(c, 126) / vol(c),
    "52-week-high proximity": lambda c: c / c.rolling(252).max(),
    "rank(12-1)+rank(6-1)+rank(52wk high)": lambda c: rank(momentum_scores(c)) + rank(mom(c, 126)) + rank(c / c.rolling(252).max()),
    "12-1, only if within 15% of 52wk high": lambda c: momentum_scores(c).where(c / c.rolling(252).max() >= 0.85),
}
out = []
for start in ("2018-01-01", "2021-01-01", "2023-01-01"):
    ts = pd.Timestamp(start)
    for name, fn in VARIANTS.items():
        rb.momentum_scores = fn
        for N in (10, 20):
            r = rb.rotation_backtest(feed, ts, top_n=N, capital=1e6, membership=mem)
            d = dict(start=start[:4], name=name, N=N, cagr=r["cagr_pct"], mdd=r["max_drawdown_pct"], turnover=r["turnover_per_year"])
            print(d, flush=True); out.append(d)
json.dump(out, open("/tmp/study/ranking_variants.json", "w"))
