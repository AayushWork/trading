import time
import pandas as pd
from datetime import datetime
from config.config import RiskConfig
from src.risk.risk_manager import RiskManager
from src.strategies.pattern_breakout import ChampionshipPatternBreakout
from src.backtest.backtester import Backtester
from src.data.historical import HistoricalDataManager
from src.screener.screener import StockScreener

def main():
    print("=" * 80)
    print("🚀 NIFTY 500 MULTI-PERIOD STUDY VALIDATION & PERFORMANCE BENCHMARK")
    print("=" * 80)

    # 1. Fetch official Nifty 500 symbols
    symbols = StockScreener.get_nifty_500_symbols()
    print(f"\n[1/3] Loaded Universe: {len(symbols)} official Nifty 500 constituents.")

    # 2. Batch download / cache load
    data_mgr = HistoricalDataManager()
    from_date = datetime(2000, 1, 1)
    to_date = datetime.now()

    print(f"[2/3] Fetching 2000-2026 data for all {len(symbols)} stocks via incremental cache...")
    t0 = time.perf_counter()
    
    full_data_feed = data_mgr.get_multi_decade_batch(
        symbols=symbols,
        from_date=from_date,
        to_date=to_date,
        max_workers=12,
    )
    t_fetch = time.perf_counter() - t0
    print(f"✅ Data Ready: {len(full_data_feed)} active symbol feeds loaded in {t_fetch:.2f} seconds.")

    # 3. Multi-Period Horizons Execution
    periods = [
        ("Last 5 Years (2021-2026)", 2021),
        ("Last 10 Years (2016-2026)", 2016),
        ("Last 15 Years (2011-2026)", 2011),
        ("Last 20 Years (2006-2026)", 2006),
        ("Last 25+ Years (2000-2026)", 2000),
    ]

    strategy = ChampionshipPatternBreakout()
    initial_capital = 100000.0
    stcg_tax_rate = 0.20
    fno_tax_rate = 0.30
    risk_cfg = RiskConfig(initial_capital=initial_capital)

    print(f"\n[3/3] Running Event-Driven Backtest across 5 horizons for {strategy.name}...")
    t_sim_start = time.perf_counter()

    matrix_results = []
    for label, s_year in periods:
        start_dt = pd.to_datetime(f"{s_year}-01-01")
        period_feed = {s: df.loc[start_dt:].copy() for s, df in full_data_feed.items() if len(df.loc[start_dt:]) > 50}

        if period_feed:
            period_risk_mgr = RiskManager(risk_cfg, "full_capital")
            backtester = Backtester(
                strategy=strategy,
                risk_manager=period_risk_mgr,
                initial_capital=initial_capital,
                equity_stcg_rate=stcg_tax_rate,
                fno_tax_rate=fno_tax_rate,
            )
            res = backtester.run(period_feed)
            if res:
                matrix_results.append(
                    {
                        "Time Horizon": label,
                        "Start Capital": f"₹{initial_capital:,.0f}",
                        "Gross Value": f"₹{res['final_portfolio_value']:,.2f}",
                        "Charges Paid": f"₹{res['total_charges_paid']:,.2f}",
                        "Tax Paid": f"₹{res['tax_paid']:,.2f}",
                        "Net Value (Post-Tax)": f"₹{res['net_final_value_after_tax']:,.2f}",
                        "Gross CAGR": f"{res['gross_cagr_pct']:.2f}%",
                        "Net CAGR (Post-Tax)": f"{res['cagr_pct']:.2f}%",
                        "Max Drawdown": f"{res['max_drawdown_pct']:.2f}%",
                        "Trades": res["total_trades"],
                        "Profit Factor": f"{res['profit_factor']:.2f}",
                    }
                )

    t_sim = time.perf_counter() - t_sim_start
    print(f"✅ Multi-Period Simulation Complete in {t_sim:.2f} seconds!")

    print("\n" + "=" * 80)
    print("🏆 TAX & CHARGES ADJUSTED PERFORMANCE SUMMARY (NIFTY 500 UNIVERSE)")
    print("=" * 80)
    res_df = pd.DataFrame(matrix_results)
    print(res_df.to_string(index=False))
    print("=" * 80)

if __name__ == "__main__":
    main()
