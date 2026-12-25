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
    # Brokerage: ₹40
    assert charges.brokerage == 40.0
    # STT: 0.02% on sell side (12,60,000 * 0.0002) = ₹252.00
    assert charges.stt == 252.0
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
    # Brokerage: ₹40
    assert charges.brokerage == 40.0
    # STT: 0.1% on sell side premium (30,000 * 0.001) = ₹30.00
    assert charges.stt == 30.0
    # Exchange txn (NSE Options 0.03503% on 50,000) = ₹17.52
    assert charges.exchange_txn_charge == 17.52
    assert charges.total_charges > 90.0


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
