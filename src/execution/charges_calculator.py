from dataclasses import dataclass
from typing import Dict, Any


@dataclass
class TradeCharges:
    brokerage: float
    stt: float
    exchange_txn_charge: float
    gst: float
    sebi_charges: float
    stamp_duty: float
    dp_charges: float

    @property
    def total_charges(self) -> float:
        return (
            self.brokerage
            + self.stt
            + self.exchange_txn_charge
            + self.gst
            + self.sebi_charges
            + self.stamp_duty
            + self.dp_charges
        )


class IndianMarketChargesCalculator:
    """
    Calculates exact regulatory charges, brokerage, and taxes matching Zerodha's fee structure:
    - Brokerage: ₹0 Delivery (CNC) / ₹20 or 0.03% for MIS / Flat ₹20 for FnO
    - STT (Securities Transaction Tax):
        - Delivery: 0.1% on Buy & Sell
        - Intraday / Futures: 0.02% on Sell
    - Exchange Txn Charges (NSE): 0.00297% for Equity / 0.00173% for Futures
    - GST: 18% on (Brokerage + Exchange Txn Charges + SEBI Charges)
    - SEBI Turnover Charges: ₹10 per crore (0.0001%)
    - Stamp Duty (Buy side): 0.015% Delivery / 0.002% Futures
    - DP Charges (CDSL): ₹15.34 (₹13 + 18% GST) per sell debit (Delivery only)
    """

    @staticmethod
    def calculate_trade_charges(
        buy_value: float,
        sell_value: float,
        is_fno: bool = False,
        is_intraday: bool = False,
    ) -> TradeCharges:
        turnover = buy_value + sell_value

        if is_fno:
            # FnO Futures / Options Brokerage: ₹20 per order (Buy + Sell = ₹40)
            brokerage = 40.0
            # STT: 0.02% on sell side
            stt = round(sell_value * 0.0002, 2)
            # Exchange charge (NSE Futures): 0.00173%
            exchange_txn = round(turnover * 0.0000173, 2)
            # Stamp duty: 0.002% on buy side
            stamp_duty = round(buy_value * 0.00002, 2)
            dp_charges = 0.0
        else:
            # Equity Delivery: ₹0 Brokerage (Zerodha model)
            brokerage = 0.0 if not is_intraday else min(40.0, turnover * 0.0003)
            # STT: 0.1% on buy and sell
            stt = round((buy_value + sell_value) * 0.001, 2)
            # Exchange charge (NSE Equity): 0.00297%
            exchange_txn = round(turnover * 0.0000297, 2)
            # Stamp duty: 0.015% on buy side
            stamp_duty = round(buy_value * 0.00015, 2)
            # CDSL DP charges: ₹15.34 per delivery sell transaction
            dp_charges = 15.34 if not is_intraday and sell_value > 0 else 0.0

        # SEBI charges: ₹10 per crore (0.0001%)
        sebi_charges = round(turnover * 0.000001, 2)

        # GST: 18% on (Brokerage + Exchange Txn Charges + SEBI Charges)
        gst = round((brokerage + exchange_txn + sebi_charges) * 0.18, 2)

        return TradeCharges(
            brokerage=brokerage,
            stt=stt,
            exchange_txn_charge=exchange_txn,
            gst=gst,
            sebi_charges=sebi_charges,
            stamp_duty=stamp_duty,
            dp_charges=dp_charges,
        )

    @staticmethod
    def calculate_tax(
        net_profit_before_tax: float,
        is_fno: bool = False,
        equity_stcg_rate: float = 0.20,  # 20% Short Term Capital Gains
        fno_income_tax_rate: float = 0.30,  # 30% Non-speculative business income
    ) -> float:
        """Calculates tax on net realized gains (no tax on net losses)."""
        if net_profit_before_tax <= 0:
            return 0.0

        rate = fno_income_tax_rate if is_fno else equity_stcg_rate
        return round(net_profit_before_tax * rate, 2)
