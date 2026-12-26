import pytest
from datetime import datetime, timedelta

from config.config import RiskConfig
from src.risk.risk_manager import RiskManager
from src.strategies.ema_momentum import EMAMomentumBreakout
from src.backtest.backtester import Backtester
from src.data.historical import HistoricalDataManager


def test_backtester_runs_and_produces_metrics():
    strategy = EMAMomentumBreakout()
    risk_cfg = RiskConfig(initial_capital=100000.0)
    risk_mgr = RiskManager(risk_cfg)
    backtester = Backtester(strategy=strategy, risk_manager=risk_mgr, initial_capital=100000.0)

    from_date = datetime(2025, 1, 1)
    to_date = datetime(2025, 12, 31)

    data_feed = {
        "RELIANCE": HistoricalDataManager.generate_mock_ohlcv("RELIANCE", from_date, to_date),
        "TCS": HistoricalDataManager.generate_mock_ohlcv("TCS", from_date, to_date),
    }

    report = backtester.run(data_feed)

    assert "initial_capital" in report
    assert report["initial_capital"] == 100000.0
    assert "total_return_pct" in report
    assert "total_net_return_pct" in report
    assert "total_charges_paid" in report
    assert "tax_paid" in report
    assert "gross_portfolio_value_pre_charges" in report
    assert "gross_cagr_pct" in report
    assert "cagr_pct" in report
    assert "win_rate_pct" in report
    assert "final_portfolio_value" in report
    assert "net_final_value_after_tax" in report

    # Accounting consistency check
    pre_charges_gross = report["gross_portfolio_value_pre_charges"]
    charges = report["total_charges_paid"]
    pre_tax_net = report["final_portfolio_value"]
    tax = report["tax_paid"]
    post_tax_net = report["net_final_value_after_tax"]

    assert pytest.approx(pre_charges_gross - charges, 0.01) == pre_tax_net
    assert pytest.approx(pre_tax_net - tax, 0.01) == post_tax_net


def test_backtester_multi_symbol_speed():
    import time
    from src.strategies.pattern_breakout import ChampionshipPatternBreakout

    strategy = ChampionshipPatternBreakout()
    risk_cfg = RiskConfig(initial_capital=100000.0)
    risk_mgr = RiskManager(risk_cfg, allocation_model="full_capital")
    backtester = Backtester(strategy=strategy, risk_manager=risk_mgr, initial_capital=100000.0)

    from_date = datetime(2010, 1, 1)
    to_date = datetime(2025, 12, 31)

    # 20 stocks with 15 years of data (~4,000 bars each)
    symbols = [f"STOCK_{i}" for i in range(20)]
    data_feed = {s: HistoricalDataManager.generate_mock_ohlcv(s, from_date, to_date) for s in symbols}

    start_time = time.perf_counter()
    report = backtester.run(data_feed)
    duration = time.perf_counter() - start_time

    assert report is not None
    assert "cagr_pct" in report
    # 20 stocks x 15 years should finish in under 1.5 seconds
    assert duration < 1.5
