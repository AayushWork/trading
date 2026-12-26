import pytest
from src.execution.charges_calculator import IndianMarketChargesCalculator


def test_equity_delivery_charges():
    # Buy 100 shares @ 1000 = 1,00,000, Sell @ 1100 = 1,10,000
    charges = IndianMarketChargesCalculator.calculate_trade_charges(
        buy_value=100000.0,
        sell_value=110000.0,
        is_fno=False,
        is_intraday=False,
    )

    # STT: 0.1% of (100k + 110k) = ₹210
    assert charges.stt == 210.0
    # DP charges: ₹15.34
    assert charges.dp_charges == 15.34
    # Brokerage: ₹0
    assert charges.brokerage == 0.0
    assert charges.total_charges > 230.0


def test_fno_futures_charges():
    # Buy Futures 1 lot (e.g. NIFTY) @ 25,000 * 50 = ₹12,50,000, Sell @ 25,200 * 50 = ₹12,60,000
    charges = IndianMarketChargesCalculator.calculate_trade_charges(
        buy_value=1250000.0,
        sell_value=1260000.0,
        is_fno=True,
    )
    # Brokerage: 0.03% or ₹20 per order, whichever is lower -> ₹20 each leg
    assert charges.brokerage == 40.0
    # STT: 0.05% on sell side (12,60,000 * 0.0005) = ₹630.00
    assert charges.stt == 630.0
    # Exchange txn: 0.00183% on turnover of 25,10,000
    assert charges.exchange_txn_charge == pytest.approx(45.93, abs=0.01)
    # Stamp duty: 0.002% on buy side (12,50,000 * 0.00002) = ₹25.00
    assert charges.stamp_duty == 25.0
    # DP charges: ₹0
    assert charges.dp_charges == 0.0
    assert charges.total_charges > 350.0


def test_fno_options_charges():
    # Buy 2 lots Options (100 qty) premium @ ₹200 = ₹20,000; Sell @ ₹300 = ₹30,000
    charges = IndianMarketChargesCalculator.calculate_trade_charges(
        buy_value=20000.0,
        sell_value=30000.0,
        is_options=True,
    )
    # Brokerage: flat ₹20 per order
    assert charges.brokerage == 40.0
    # STT: 0.15% on sell side premium (30,000 * 0.0015) = ₹45.00
    assert charges.stt == 45.0
    # Exchange txn (NSE options 0.03553% on 50,000) = ₹17.77
    assert charges.exchange_txn_charge == pytest.approx(17.77, abs=0.01)
    assert charges.total_charges > 90.0


def test_small_futures_brokerage_uses_percentage_cap():
    # 0.03% of ₹50,000 = ₹15 < ₹20
    charges = IndianMarketChargesCalculator.calculate_trade_charges(
        buy_value=50000.0, sell_value=50000.0, is_fno=True
    )
    assert charges.brokerage == pytest.approx(30.0)


def test_equity_charge_rates_match_published_values():
    charges = IndianMarketChargesCalculator.calculate_trade_charges(buy_value=100000.0, sell_value=100000.0)
    # NSE equity 0.00307% on 2,00,000 = 6.14
    assert charges.exchange_txn_charge == pytest.approx(6.14, abs=0.01)
    # Stamp duty 0.015% on buy side = 15
    assert charges.stamp_duty == pytest.approx(15.0)
    # SEBI Rs 10 / crore on turnover = 0.2
    assert charges.sebi_charges == pytest.approx(0.2)
    # GST 18% on (brokerage + txn + SEBI)
    assert charges.gst == pytest.approx((0.0 + 6.14 + 0.2) * 0.18, abs=0.01)


def test_tax_calculation():
    # Net profit: ₹10,000
    stcg_tax = IndianMarketChargesCalculator.calculate_tax(
        net_profit_before_tax=10000.0,
        is_fno=False,
        equity_stcg_rate=0.20,
    )
    assert stcg_tax == 2000.0  # 20% STCG

    fno_tax = IndianMarketChargesCalculator.calculate_tax(
        net_profit_before_tax=10000.0,
        is_fno=True,
        fno_income_tax_rate=0.30,
    )
    assert fno_tax == 3000.0  # 30% FnO Tax


def test_equity_tax_stcg_flat_rate():
    from datetime import datetime
    tax = IndianMarketChargesCalculator.calculate_equity_tax([(datetime(2025, 6, 1), 30, 10000.0)])
    assert tax == 2000.0


def test_equity_tax_ltcg_exemption_and_rate():
    from datetime import datetime
    # 2,25,000 LTCG: 1,25,000 exempt, 1,00,000 taxed at 12.5%
    tax = IndianMarketChargesCalculator.calculate_equity_tax([(datetime(2025, 6, 1), 400, 225000.0)])
    assert tax == 12500.0
    # Below exemption -> no tax
    assert IndianMarketChargesCalculator.calculate_equity_tax([(datetime(2025, 6, 1), 400, 100000.0)]) == 0.0


def test_equity_tax_holding_period_boundary():
    from datetime import datetime
    # Exactly 365 days is still short-term; 366 is long-term
    assert IndianMarketChargesCalculator.calculate_equity_tax([(datetime(2025, 6, 1), 365, 10000.0)]) == 2000.0
    assert IndianMarketChargesCalculator.calculate_equity_tax([(datetime(2025, 6, 1), 366, 10000.0)]) == 0.0


def test_equity_tax_short_term_loss_offsets_long_term_gain():
    from datetime import datetime
    tax = IndianMarketChargesCalculator.calculate_equity_tax(
        [(datetime(2025, 6, 1), 400, 200000.0), (datetime(2025, 7, 1), 10, -50000.0)]
    )
    # LT 200000 - 50000 = 150000; minus 125000 exemption = 25000 * 12.5%
    assert tax == pytest.approx(3125.0)


def test_equity_tax_losses_do_not_cross_financial_years():
    from datetime import datetime
    # Loss in FY24-25 (Feb 2025) must not reduce gain in FY25-26 (Jun 2025)
    tax = IndianMarketChargesCalculator.calculate_equity_tax(
        [(datetime(2025, 2, 1), 10, -50000.0), (datetime(2025, 6, 1), 10, 10000.0)]
    )
    assert tax == 2000.0


def test_equity_tax_net_loss_pays_nothing():
    from datetime import datetime
    assert IndianMarketChargesCalculator.calculate_equity_tax([(datetime(2025, 6, 1), 10, -5000.0)]) == 0.0
