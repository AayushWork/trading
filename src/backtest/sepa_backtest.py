"""
Daily portfolio simulation of the SEPA-style system (see src/strategies/sepa.py). Long-only, cash only, no leverage.

Rules:
- A signal on a bar's close is filled at the next open (skipped if the open gaps more than 5% above the pivot).
- Initial stop `stop_pct` below the fill. Position size = risk_pct of equity / (fill - stop), capped at
  max_position_pct of equity and at available cash. At most `max_positions` open positions.
- Stops trigger on the day's low and fill at the stop, or at the open if the stock gaps below it.
- After a gain of `breakeven_gain` the stop moves up to the entry price. If `trail_pct` is set the stop also trails
  that fraction below the highest close. With `trend_exit`, a close below the 50-day average exits at the next open. Entries are blocked while the market regime is off (open positions keep their stops).
- `leverage` > 1 lets cash go negative down to -(leverage-1) x equity (a margin loan) and charges `interest_per_day`
  (Zerodha MTF: 0.04%) per calendar day on the borrowed amount. Forced liquidation by the broker is NOT modelled, so
  results at high leverage are better than reality; a run ends if equity reaches zero.
"""
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

COST_PER_SIDE = 0.0017


def sepa_backtest(
    panels: Dict[str, pd.DataFrame],
    signals: Dict[str, pd.DataFrame],
    start_date: pd.Timestamp,
    regime: Optional[pd.Series] = None,
    capital: float = 1_000_000.0,
    risk_pct: float = 0.0125,
    stop_pct: float = 0.07,
    max_positions: int = 6,
    max_position_pct: float = 0.25,
    breakeven_gain: float = 0.15,
    trend_exit: bool = True,
    trail_pct: Optional[float] = None,
    cost_per_side: float = COST_PER_SIDE,
    tax_rate: float = 0.20,
    leverage: float = 1.0,
    interest_per_day: float = 0.0004,
) -> Dict[str, Any]:
    close, openp, high, low = (panels[k].to_numpy() for k in ("close", "open", "high", "low"))
    idx = panels["close"].index
    symbols = list(panels["close"].columns)
    sma50 = panels["close"].rolling(50).mean().to_numpy()
    sig = signals["signal"].to_numpy()
    rs = signals["rs"].to_numpy()
    pivot = signals["pivot"].to_numpy()
    reg = np.ones(len(idx), dtype=bool) if regime is None else regime.reindex(idx).fillna(False).to_numpy()

    first = int(np.searchsorted(idx.values, np.datetime64(pd.Timestamp(start_date))))
    if len(idx) - first < 30:
        return {}

    cash = float(capital)
    pos: Dict[int, Dict[str, float]] = {}
    last = np.full(len(symbols), np.nan)
    pending: List[int] = []  # symbol columns signalled yesterday
    exit_next: set = set()
    curve: Dict[pd.Timestamp, float] = {}
    invested: List[float] = []
    trades: List[Dict[str, Any]] = []
    cost_paid = 0.0

    def equity() -> float:
        return cash + sum(p["shares"] * (last[j] if not np.isnan(last[j]) else p["entry"]) for j, p in pos.items())

    def sell(j: int, px: float, i: int, reason: str) -> None:
        nonlocal cash, cost_paid
        p = pos.pop(j)
        proceeds = p["shares"] * px
        fee = proceeds * cost_per_side
        cash += proceeds - fee
        cost_paid += fee
        trades.append({"symbol": symbols[j], "entry": p["entry"], "exit": px, "ret": px / p["entry"] - 1 - 2 * cost_per_side,
                       "days": i - p["i"], "reason": reason, "entry_date": idx[p["i"]], "exit_date": idx[i]})

    for i in range(first, len(idx)):
        # 1) exits flagged by yesterday's close (below the 50-day average) fill at today's open
        for j in list(exit_next):
            if j in pos and not np.isnan(openp[i, j]):
                sell(j, openp[i, j], i, "trend")
        exit_next.clear()

        # 2) entries signalled yesterday, best RS first
        eq0 = equity()
        for j in sorted(pending, key=lambda c: -(rs[i - 1, c] if not np.isnan(rs[i - 1, c]) else 0)):
            if len(pos) >= max_positions or j in pos or np.isnan(openp[i, j]):
                continue
            o = openp[i, j]
            if o > pivot[i - 1, j] * 1.05:
                continue
            stop = o * (1 - stop_pct)
            buying_power = cash + (leverage - 1.0) * eq0
            shares = int(min(risk_pct * eq0 / (o - stop), max_position_pct * eq0 / o, buying_power / (o * (1 + cost_per_side))))
            if shares < 1:
                continue
            spend = shares * o
            fee = spend * cost_per_side
            cash -= spend + fee
            cost_paid += fee
            pos[j] = {"shares": shares, "entry": o, "stop": stop, "i": i}
        pending = []

        # 3) stops on the day's range
        for j in list(pos):
            if np.isnan(low[i, j]):
                continue
            p = pos[j]
            if low[i, j] <= p["stop"]:
                sell(j, min(openp[i, j], p["stop"]) if not np.isnan(openp[i, j]) else p["stop"], i, "stop")

        # 4) mark, update stops, flag trend exits, collect tomorrow's candidates
        for j in range(len(symbols)):
            if not np.isnan(close[i, j]):
                last[j] = close[i, j]
        for j, p in pos.items():
            if close[i, j] >= p["entry"] * (1 + breakeven_gain):
                p["stop"] = max(p["stop"], p["entry"])
            if trail_pct and not np.isnan(close[i, j]):
                p["peak"] = max(p.get("peak", p["entry"]), close[i, j])
                p["stop"] = max(p["stop"], p["peak"] * (1 - trail_pct))
            if trend_exit and not np.isnan(sma50[i, j]) and close[i, j] < sma50[i, j]:
                exit_next.add(j)
        if cash < 0:
            days = (idx[i] - idx[i - 1]).days if i > first else 1
            cash += cash * interest_per_day * days  # interest on the margin loan
        curve[idx[i]] = equity()
        if curve[idx[i]] <= 0:
            curve[idx[i]] = 0.0
            break
        invested.append(1.0 - cash / curve[idx[i]])
        if reg[i] and len(pos) < max_positions:
            pending = [int(j) for j in np.nonzero(sig[i])[0] if j not in pos]

    eq = pd.Series(curve)
    years = max((eq.index[-1] - eq.index[0]).days / 365.25, 1e-9)
    cagr = (eq.iloc[-1] / capital) ** (1 / years) - 1
    year_end = eq.groupby(eq.index.year).last()
    prev, taxed = float(capital), float(capital)
    for v in year_end:
        gain = v / prev - 1.0
        taxed *= 1.0 + (gain * (1.0 - tax_rate) if gain > 0 else gain)
        prev = float(v)
    rets = np.array([t["ret"] for t in trades]) if trades else np.array([])
    wins, losses = rets[rets > 0], rets[rets <= 0]
    return {
        "equity_curve": eq,
        "cagr_pct": round(cagr * 100, 2),
        "cagr_after_tax_pct": round(((taxed / capital) ** (1 / years) - 1) * 100, 2),
        "max_drawdown_pct": round(float((eq / eq.cummax() - 1).min()) * 100, 2),
        "trades": len(trades),
        "win_rate_pct": round(100 * len(wins) / len(rets), 1) if len(rets) else 0.0,
        "avg_win_pct": round(100 * wins.mean(), 1) if len(wins) else 0.0,
        "avg_loss_pct": round(100 * losses.mean(), 1) if len(losses) else 0.0,
        "avg_invested_pct": round(100 * float(np.mean(invested)), 1),
        "costs_paid": round(cost_paid, 2),
        "open_positions": len(pos),
        "years": round(years, 2),
        "trade_log": trades,
    }
