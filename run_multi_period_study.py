import pandas as pd
import numpy as np
from datetime import datetime
from pathlib import Path
from src.data.historical import HistoricalDataManager

data_mgr = HistoricalDataManager()

HIGH_GROWTH_UNIVERSE = [
    "TRENT", "DIXON", "POLYCAB", "PERSISTENT", "ASTRAL", 
    "BEL", "HAL", "SOLARINDS", "TITAN", "BAJFINANCE", 
    "CUMMINSIND", "HAVELLS", "COFORGE",
    "DEEPAKNTR", "PIIND", "VOLTAS", "CHOLAFIN", "SUPREMEIND",
    "NIFTYBEES", "JUNIORBEES", "BANKBEES", "ITBEES"
]

from_date = datetime(2000, 1, 1)
to_date = datetime.now()

universe_data = {}
for sym in HIGH_GROWTH_UNIVERSE:
    df = data_mgr.get_multi_decade_data(sym, from_date, to_date)
    if not df.empty and len(df) > 200:
        universe_data[sym] = df

def simulate_quant_momentum(
    data_dict,
    start_year=2000,
    end_year=2026,
    fast_ema=20,
    slow_ema=50,
    trend_ema=100,
    max_positions=3,
    initial_cap=100000.0,
):
    start_dt = pd.to_datetime(f"{start_year}-01-01")
    end_dt = pd.to_datetime(f"{end_year}-12-31")

    ind_data = {}
    for s, df in data_dict.items():
        sub = df.loc[start_dt:end_dt].copy()
        if len(sub) > 60:
            sub["fast"] = sub["close"].ewm(span=fast_ema, adjust=False).mean()
            sub["slow"] = sub["close"].ewm(span=slow_ema, adjust=False).mean()
            sub["trend"] = sub["close"].ewm(span=trend_ema, adjust=False).mean()
            sub["roc"] = sub["close"].pct_change(63)
            ind_data[s] = sub

    if not ind_data:
        return None

    all_dates = sorted(list(set(ts for df in ind_data.values() for ts in df.index)))
    if len(all_dates) < 50:
        return None

    cash = initial_cap
    positions = {} # sym -> {qty, entry, last_price}
    equity_curve = []
    trades = []

    for dt in all_dates:
        # Update last known prices
        for s in list(positions.keys()):
            if dt in ind_data[s].index:
                close = float(ind_data[s].loc[dt, "close"])
                slow = float(ind_data[s].loc[dt, "slow"])
                positions[s]["last_price"] = close
                
                # Exit signal: close drops below slow EMA
                if close < slow:
                    qty = positions[s]["qty"]
                    entry = positions[s]["entry"]
                    cash += (qty * close)
                    trades.append(close / entry - 1.0)
                    del positions[s]

        # Check Entries
        candidates = []
        for s, df in ind_data.items():
            if s not in positions and dt in df.index:
                row = df.loc[dt]
                close, fast, slow, trend, roc = float(row["close"]), float(row["fast"]), float(row["slow"]), float(row["trend"]), float(row["roc"]) if not np.isnan(row["roc"]) else -1
                if close > trend and fast > slow and close > fast and roc > 0.05:
                    candidates.append((s, roc, close))

        candidates.sort(key=lambda x: x[1], reverse=True)

        open_slots = max_positions - len(positions)
        if open_slots > 0 and candidates:
            port_val = cash + sum(pos["qty"] * pos["last_price"] for pos in positions.values())
            slot_capital = port_val / max_positions
            for s, roc, close in candidates[:open_slots]:
                alloc = min(cash, slot_capital)
                qty = int(alloc / close)
                if qty > 0 and (qty * close) <= cash:
                    cash -= (qty * close)
                    positions[s] = {"qty": qty, "entry": close, "last_price": close}

        curr_val = cash + sum(pos["qty"] * pos["last_price"] for pos in positions.values())
        equity_curve.append(curr_val)

    years = (all_dates[-1] - all_dates[0]).days / 365.25
    final_val = equity_curve[-1]
    cagr = (((final_val / initial_cap) ** (1.0 / max(years, 0.1))) - 1.0) * 100.0

    eq_series = pd.Series(equity_curve)
    rolling_max = eq_series.cummax()
    dd = (eq_series - rolling_max) / rolling_max * 100.0
    max_dd = abs(float(dd.min()))

    win_trades = [t for t in trades if t > 0]
    win_rate = (len(win_trades) / len(trades) * 100.0) if trades else 0.0

    return {
        "start_year": start_year,
        "years": round(years, 1),
        "initial_capital": initial_cap,
        "final_value": round(final_val, 2),
        "total_return_pct": round((final_val - initial_cap) / initial_cap * 100.0, 1),
        "cagr_pct": round(cagr, 2),
        "max_drawdown_pct": round(max_dd, 2),
        "win_rate_pct": round(win_rate, 1),
        "total_trades": len(trades),
    }

periods = [
    ("Last 5 Years (2021-2026)", 2021),
    ("Last 10 Years (2016-2026)", 2016),
    ("Last 15 Years (2011-2026)", 2011),
    ("Last 20 Years (2006-2026)", 2006),
    ("Last 25+ Years (2000-2026)", 2000),
]

print("\n" + "="*90)
print("MULTI-PERIOD QUANTITATIVE STUDY: NIFTY 500 MOMENTUM & ETFS (₹1,00,000 INITIAL CAPITAL)")
print("="*90)
for label, s_year in periods:
    r = simulate_quant_momentum(universe_data, start_year=s_year, end_year=2026, max_positions=3)
    if r:
        print(f"[{label:<28}] -> Final: ₹{r['final_value']:14,.2f} | CAGR: {r['cagr_pct']:5.2f}% | Max DD: {r['max_drawdown_pct']:5.2f}% | Win Rate: {r['win_rate_pct']:4.1f}% ({r['total_trades']} trades)")
print("="*90)
