"""Backtest of the monthly 12-1 momentum rotation (see src/strategies/momentum_rotation.py)."""
from typing import Any, Dict, Optional

import pandas as pd

from src.strategies.momentum_rotation import (
    TOP_N,
    build_panels,
    momentum_scores,
    plan_rotation,
    select_targets,
)

COST_PER_SIDE = 0.0017  # STT 0.1% + stamp/exchange/SEBI ~0.02% + 0.05% slippage


def rotation_backtest(
    feed: Dict[str, pd.DataFrame],
    start_date: pd.Timestamp,
    top_n: int = TOP_N,
    capital: float = 100000.0,
    cost_per_side: float = COST_PER_SIDE,
    membership: Optional[pd.DataFrame] = None,
    tax_rate: float = 0.20,
    eligible: Optional[pd.DataFrame] = None,
    regime: Optional[pd.Series] = None,
) -> Dict[str, Any]:
    """
    Month-end signal, fills at the next session's open, daily mark-to-market at the close.
    `feed` holds daily OHLCV frames (include >= 1 year of history before `start_date` for the 12-1 window).
    `membership` (optional) has columns symbol, valid_from, valid_to (NaT = still a member); when given, only
    symbols in the index on the signal date are eligible. Without it the universe is whatever is in `feed`,
    which for today's constituents is survivorship-biased.
    `eligible` (optional bool panel, dates x symbols) further restricts the symbols allowed on each signal date, and
    `regime` (optional bool Series by date) holds everything in cash on signal dates where it is False.
    Tax is approximate: `tax_rate` of each calendar year's positive gain, no loss carry-forward.
    """
    close, openp, value = build_panels(feed)
    scores = momentum_scores(close)
    idx = close.index
    if eligible is not None:
        eligible = eligible.reindex(index=idx, columns=close.columns).fillna(False).astype(bool)
    if regime is not None:
        regime = regime.reindex(idx).fillna(False).astype(bool)
    dates = idx[idx >= pd.Timestamp(start_date)]
    if len(dates) < 30:
        return {}
    month_ends = list(pd.Series(dates, index=dates).groupby([dates.year, dates.month]).last())
    pos = {d: i for i, d in enumerate(idx)}

    cash = float(capital)
    shares: Dict[str, int] = {}
    last_px: Dict[str, float] = {}
    curve: Dict[pd.Timestamp, float] = {}
    trades = 0
    traded_value = 0.0
    cost_paid = 0.0

    def mark(row_i: int) -> float:
        row = close.iloc[row_i]
        for s in shares:
            if pd.notna(row.get(s)):
                last_px[s] = float(row[s])
        return cash + sum(q * last_px.get(s, 0.0) for s, q in shares.items())

    for k, me in enumerate(month_ends):
        i0 = pos[me]
        if i0 + 1 >= len(idx):
            break
        end_i = pos[month_ends[k + 1]] if k + 1 < len(month_ends) else len(idx) - 1

        members = None
        if membership is not None:
            live = membership[(membership.valid_from <= me) & (membership.valid_to.isna() | (membership.valid_to > me))]
            members = set(live.symbol)
        if eligible is not None:
            ok_today = set(eligible.columns[eligible.iloc[i0].to_numpy()])
            members = ok_today if members is None else members & ok_today
        regime_on = True if regime is None else bool(regime.iloc[i0])
        targets = list(select_targets(close, value, i0, top_n, members, scores).index) if regime_on else []

        open_row = openp.iloc[i0 + 1]
        prices = {s: float(open_row[s]) for s in set(targets) | set(shares) if pd.notna(open_row.get(s))}
        for s in shares:  # a holding with no open today is valued at its last known price
            prices.setdefault(s, last_px.get(s, 0.0))
        plan = plan_rotation(targets, dict(shares), prices, cash, top_n)

        for s, q in plan["sells"]:
            proceeds = q * prices.get(s, 0.0)
            fee = proceeds * cost_per_side
            cash += proceeds - fee
            cost_paid += fee
            traded_value += proceeds
            trades += 1
            del shares[s]
        for s, q, px in plan["buys"]:
            spend = q * px
            fee = spend * cost_per_side
            if spend + fee > cash:
                q = int(cash / (px * (1 + cost_per_side)))
                if q < 1:
                    continue
                spend = q * px
                fee = spend * cost_per_side
            cash -= spend + fee
            cost_paid += fee
            traded_value += spend
            trades += 1
            shares[s] = q
            last_px[s] = px

        for j in range(i0 + 1, end_i + 1):
            curve[idx[j]] = mark(j)

    eq = pd.Series(curve)
    if eq.empty:
        return {}
    years = max((eq.index[-1] - eq.index[0]).days / 365.25, 1e-9)
    cagr = (eq.iloc[-1] / capital) ** (1 / years) - 1
    drawdown = eq / eq.cummax() - 1.0

    year_end = eq.groupby(eq.index.year).last()
    prev, taxed = float(capital), float(capital)
    for v in year_end:
        gain = v / prev - 1.0
        taxed *= 1.0 + (gain * (1.0 - tax_rate) if gain > 0 else gain)
        prev = float(v)
    cagr_after_tax = (taxed / capital) ** (1 / years) - 1

    return {
        "equity_curve": eq,
        "final_value": float(eq.iloc[-1]),
        "cagr_pct": round(cagr * 100, 2),
        "cagr_after_tax_pct": round(cagr_after_tax * 100, 2),
        "max_drawdown_pct": round(float(drawdown.min()) * 100, 2),
        "trades": trades,
        "turnover_per_year": round(traded_value / float(eq.mean()) / years, 2),
        "costs_paid": round(cost_paid, 2),
        "open_positions": len(shares),
        "years": round(years, 2),
    }
