"""
Cross-sectional 12-1 momentum rotation.

Rule: once a month (last trading day), rank liquid stocks by return from 12 months ago to 1 month ago,
hold the top N. Names that drop out of the top N are sold at the next open; open slots are filled from the
ranking with equal slot value. Held names that stay in the top N are left alone (no top-up, no trim).
No stop-losses: exits are rank-based only, which is how the strategy was tested.

Pure functions only: no network, no broker calls.
"""
from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd

LOOKBACK = 252  # trading days back for the start of the window
SKIP = 21  # most recent month is skipped (short-term reversal)
TOP_N = 20
LIQ_WINDOW = 60
MIN_MEDIAN_TURNOVER = 5e7  # Rs 5 crore median daily traded value over LIQ_WINDOW sessions


def build_panels(feed: Dict[str, pd.DataFrame]) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Aligned (close, open, traded value) matrices, dates x symbols."""
    close = pd.DataFrame({s: d["close"] for s, d in feed.items()}).sort_index()
    openp = pd.DataFrame({s: d["open"] for s, d in feed.items()}).reindex(close.index)
    value = pd.DataFrame({s: d["close"] * d["volume"] for s, d in feed.items()}).reindex(close.index)
    return close, openp, value


def momentum_scores(close: pd.DataFrame) -> pd.DataFrame:
    """12-1 momentum: close[t-SKIP] / close[t-LOOKBACK] - 1 for every date and symbol."""
    return close.shift(SKIP) / close.shift(LOOKBACK) - 1.0


def select_targets(
    close: pd.DataFrame,
    value: pd.DataFrame,
    i: int,
    top_n: int = TOP_N,
    members: Optional[Iterable[str]] = None,
    scores: Optional[pd.DataFrame] = None,
) -> pd.Series:
    """
    Top `top_n` symbols by momentum as of row `i`, best first (returned as a Series of scores).
    A symbol must have a price on row `i`, a full momentum window, median traded value above the liquidity floor
    and (if `members` is given) be in the allowed universe on that date.
    """
    scores = momentum_scores(close) if scores is None else scores
    liq = value.iloc[max(0, i - LIQ_WINDOW + 1): i + 1].median()
    ok = close.iloc[i].notna() & (liq > MIN_MEDIAN_TURNOVER)
    if members is not None:
        ok &= close.columns.isin(set(members))
    row = scores.iloc[i][ok].dropna()
    return row.nlargest(top_n)


def plan_rotation(
    targets: List[str],
    holdings: Dict[str, int],
    prices: Dict[str, float],
    cash: float,
    top_n: int = TOP_N,
) -> Dict[str, object]:
    """
    Orders needed to move from `holdings` ({symbol: shares}) to `targets` (ranked best first).
    Sells everything not in targets, then buys missing targets in rank order with slot value = equity / top_n,
    never spending more than the cash available after the sells. Whole shares only.
    """
    sells = [(s, q) for s, q in holdings.items() if s not in targets and q > 0]
    sell_proceeds = sum(q * prices.get(s, 0.0) for s, q in sells)
    equity = cash + sum(q * prices.get(s, 0.0) for s, q in holdings.items())
    slot = equity / top_n if top_n else 0.0
    free_cash = cash + sell_proceeds

    buys, skipped = [], []
    for s in targets:
        if holdings.get(s, 0) > 0:
            continue
        px = prices.get(s)
        if not px or px <= 0 or np.isnan(px):
            skipped.append((s, "no price"))
            continue
        qty = int(min(slot, free_cash) // px)
        if qty < 1:
            skipped.append((s, "price above slot size or no cash left"))
            continue
        buys.append((s, qty, px))
        free_cash -= qty * px
    return {"sells": sells, "buys": buys, "skipped": skipped, "slot_value": slot, "equity": equity}


MIN_N = 5  # fewer than this was much more volatile in the point-in-time sweep (3 stocks: -64% drawdown)
MIN_DEPLOYED = 0.90  # share of the budget that must end up invested for a suggestion to count as workable


def suggest_top_n(
    ranked: List[str], prices: Dict[str, float], budget: float, max_n: int = TOP_N
) -> Tuple[int, List[Dict[str, float]]]:
    """
    Largest N in [MIN_N, max_n] for which a fresh `budget` can buy every one of the top-N names (at least one share
    each) and invest at least MIN_DEPLOYED of it. Larger N is preferred because in the point-in-time sweep returns
    were similar from 5 stocks upward while drawdowns shrank as N grew. If no N qualifies, the N that invests the
    most is returned. Also returns one row per N for display.
    """
    rows = []
    for n in range(max_n, MIN_N - 1, -1):
        plan = plan_rotation(ranked[:n], {}, prices, budget, n)
        deployed = sum(q * px for _, q, px in plan["buys"])
        rows.append(
            {
                "n": n,
                "slot_value": plan["slot_value"],
                "buys": len(plan["buys"]),
                "skipped": len(plan["skipped"]),
                "deployed_pct": 100.0 * deployed / budget if budget > 0 else 0.0,
            }
        )
    for r in rows:  # rows run from large N to small N
        if r["skipped"] == 0 and r["deployed_pct"] >= MIN_DEPLOYED * 100:
            return int(r["n"]), rows
    best = max(rows, key=lambda r: (r["deployed_pct"], r["n"]))
    return int(best["n"]), rows

