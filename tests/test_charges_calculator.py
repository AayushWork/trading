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
