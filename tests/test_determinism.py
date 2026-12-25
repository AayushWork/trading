import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import time
import pandas as pd
from datetime import datetime
from config.config import RiskConfig
from src.risk.risk_manager import RiskManager
from src.strategies.pattern_breakout import ChampionshipPatternBreakout
from src.backtest.backtester import Backtester
from src.data.historical import HistoricalDataManager
from src.screener.screener import StockScreener

def run_study():
    symbols = StockScreener.get_nifty_500_symbols()[:20]
    data_mgr = HistoricalDataManager()
    from_date = datetime(2000, 1, 1)
    to_date = datetime.now()

    full_data_feed = data_mgr.get_multi_decade_batch(
        symbols=symbols,
        from_date=from_date,
        to_date=to_date,
        max_workers=12,
    )

    periods = [
        ("Last 5 Years (2021-2026)", 2021),
        ("Last 10 Years (2016-2026)", 2016),
        ("Last 15 Years (2011-2026)", 2011),
        ("Last 20 Years (2006-2026)", 2006),
        ("Last 25+ Years (2000-2026)", 2000),
    ]

    strategy = ChampionshipPatternBreakout()
    initial_capital = 100000.0
    risk_cfg = RiskConfig(initial_capital=initial_capital)

    results = []
    for label, s_year in periods:
        start_dt = pd.to_datetime(f"{s_year}-01-01")
        period_feed = {s: df.loc[start_dt:].copy() for s, df in full_data_feed.items() if len(df.loc[start_dt:]) > 50}

        period_risk_mgr = RiskManager(risk_cfg, "full_capital")
        backtester = Backtester(
            strategy=strategy,
            risk_manager=period_risk_mgr,
            initial_capital=initial_capital,
            equity_stcg_rate=0.20,
            fno_tax_rate=0.30,
        )
        res = backtester.run(period_feed)
        if res:
            results.append((label, res['cagr_pct'], res['net_final_value_after_tax'], res['total_trades']))
    return len(full_data_feed), results

def test_back_to_back_determinism():
    print("Running Run #1...")
    count_1, res_1 = run_study()
    print(f"Run #1 Loaded {count_1} symbols. 25Y CAGR: {res_1[-1][1]:.2f}%, Net Val: ₹{res_1[-1][2]:,.2f}")

    print("Running Run #2...")
    count_2, res_2 = run_study()
    print(f"Run #2 Loaded {count_2} symbols. 25Y CAGR: {res_2[-1][1]:.2f}%, Net Val: ₹{res_2[-1][2]:,.2f}")

    print("Running Run #3...")
    count_3, res_3 = run_study()
    print(f"Run #3 Loaded {count_3} symbols. 25Y CAGR: {res_3[-1][1]:.2f}%, Net Val: ₹{res_3[-1][2]:,.2f}")

    assert count_1 == count_2 == count_3
    assert res_1 == res_2 == res_3
    print("✅ 100% BIT-FOR-BIT IDENTICAL ACROSS ALL RUNS!")

if __name__ == "__main__":
    test_back_to_back_determinism()
