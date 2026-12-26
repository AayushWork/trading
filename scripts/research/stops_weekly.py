"""Rotation with trailing stops / weekly rebalancing (point-in-time Nifty 500, 0.17% per side). Run from repo root with PYTHONPATH=.

Signal at the close of a rebalance day, fills at the next open. A trailing stop sits `stop` below the highest close since
entry (initial stop = entry * (1 - stop)); it is hit if the day's low touches it and fills at min(open, stop).
`refill`: after a stop-out, the free slot is filled at the next open with the best-ranked eligible name not held and not
stopped out since the last rebalance; otherwise the cash waits for the next rebalance.
"""
import sys, warnings, json; warnings.filterwarnings("ignore"); sys.path.insert(0, ".")
import numpy as np, pandas as pd
from pathlib import Path
from src.strategies.momentum_rotation import build_panels, momentum_scores, plan_rotation, select_targets
from src.strategies.sepa import membership_mask

COST = 0.0017


def load():
    mem = pd.read_csv("/tmp/study/membership.csv", parse_dates=["valid_from", "valid_to"]); mem = mem[mem.index_name == "Nifty 500"]
    feed = {}
    for s in sorted(set(mem.symbol)):
        for d in ("data_cache", "/tmp/study/pitcache"):
            f = Path(d) / f"{s}_historical.csv"
            if f.exists():
                df = pd.read_csv(f, index_col=0, parse_dates=True); df.columns = [c.lower() for c in df.columns]; feed[s] = df.loc["2012-01-01":]; break
    return feed, mem


def sim(feed, mem, start, N=20, rebal="M", stop=None, refill=False, capital=1e6, score_fn=None):
    close, openp, value = build_panels(feed)
    low = pd.DataFrame({s: d["low"] for s, d in feed.items()}).reindex(close.index)
    scores = momentum_scores(close) if score_fn is None else score_fn(close)
    idx, cols = close.index, list(close.columns)
    ci = {c: i for i, c in enumerate(cols)}.__getitem__

    C, O, L = close.values, openp.values, low.values
    mmask = membership_mask(idx, close.columns, mem).values
    first = int(np.searchsorted(idx, pd.Timestamp(start)))
    dates = pd.Series(idx[first:], index=idx[first:])
    key = [dates.index.year, dates.index.month] if rebal == "M" else [dates.index.isocalendar().year.values, dates.index.isocalendar().week.values]
    signal = set(pd.DatetimeIndex(dates.groupby(key).last().values))

    cash, pos, lastpx = float(capital), {}, {}
    banned, pending = set(), None
    curve, trades, stops_hit, traded = {}, 0, 0, 0.0

    def ranked(i, k):
        members = {c for c, m in zip(cols, mmask[i]) if m}
        return list(select_targets(close, value, i, k, members, scores).index)

    for j in range(first, len(idx)):
        if pending is not None:  # fills at today's open from yesterday's decision
            targets = pending; pending = None
            prices = {s: float(O[j, ci(s)]) for s in set(targets) | set(pos) if not np.isnan(O[j, ci(s)])}
            for s in pos: prices.setdefault(s, lastpx.get(s, 0.0))
            equity = cash + sum(p["q"] * prices.get(s, 0.0) for s, p in pos.items())
            plan = plan_rotation(targets, {s: p["q"] for s, p in pos.items()}, prices, cash, N)
            for s, q in plan["sells"]:
                v = q * prices.get(s, 0.0); cash += v * (1 - COST); traded += v; trades += 1; del pos[s]
            for s, q, px in plan["buys"]:
                spend = q * px
                if spend * (1 + COST) > cash:
                    q = int(cash / (px * (1 + COST)))
                    if q < 1: continue
                    spend = q * px
                cash -= spend * (1 + COST); traded += spend; trades += 1
                pos[s] = dict(q=q, entry=px, hi=px, stop=px * (1 - stop) if stop else 0.0); lastpx[s] = px
        stopped_today = False
        if stop:
            for s in list(pos):
                k = ci(s); lo = L[j, k]
                if not np.isnan(lo) and lo <= pos[s]["stop"]:
                    fill = min(float(O[j, k]), pos[s]["stop"]) if not np.isnan(O[j, k]) else pos[s]["stop"]
                    v = pos[s]["q"] * fill; cash += v * (1 - COST); traded += v; trades += 1; stops_hit += 1
                    banned.add(s); del pos[s]; stopped_today = True
        for s, p in pos.items():
            k = ci(s)
            if not np.isnan(C[j, k]):
                lastpx[s] = float(C[j, k])
                if stop and C[j, k] > p["hi"]:
                    p["hi"] = float(C[j, k]); p["stop"] = max(p["stop"], p["hi"] * (1 - stop))
        curve[idx[j]] = cash + sum(p["q"] * lastpx.get(s, 0.0) for s, p in pos.items())
        if j + 1 >= len(idx): break
        if idx[j] in signal:
            banned.clear(); pending = ranked(j, N)
        elif stopped_today and refill:
            held = list(pos)
            extra = [s for s in ranked(j, N + 15) if s not in pos and s not in banned][: max(N - len(held), 0)]
            pending = held + extra
    eq = pd.Series(curve); yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    return dict(cagr=round(((eq.iloc[-1] / capital) ** (1 / yrs) - 1) * 100, 1), mdd=round(float((eq / eq.cummax() - 1).min()) * 100, 1),
                trades=trades, stops=stops_hit, turnover=round(traded / float(eq.mean()) / yrs, 1), eq=eq)


if __name__ == "__main__":
    feed, mem = load()
    cfgs = [
        ("monthly, no stop", dict(rebal="M")),
        ("monthly, 10% trail, cash waits", dict(rebal="M", stop=0.10)),
        ("monthly, 10% trail, refill", dict(rebal="M", stop=0.10, refill=True)),
        ("monthly, 15% trail, refill", dict(rebal="M", stop=0.15, refill=True)),
        ("monthly, 20% trail, refill", dict(rebal="M", stop=0.20, refill=True)),
        ("weekly, no stop", dict(rebal="W")),
        ("weekly, 10% trail, refill", dict(rebal="W", stop=0.10, refill=True)),
        ("weekly, 20% trail, refill", dict(rebal="W", stop=0.20, refill=True)),
    ]
    out = []
    for N in (20, 10):
        for start in ("2018-01-01", "2021-01-01", "2023-01-01"):
            for name, kw in cfgs:
                r = sim(feed, mem, start, N=N, **kw); r.pop("eq")
                d = dict(N=N, start=start[:4], name=name, **r); print(d, flush=True); out.append(d)
    json.dump(out, open("/tmp/study/stops_weekly.json", "w"))
