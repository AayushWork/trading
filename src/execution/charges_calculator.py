from dataclasses import dataclass
from datetime import datetime
from typing import Dict, Any, Iterable, Tuple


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
    Zerodha charges as published on https://zerodha.com/charges (verified Dec 2026, post Budget-2026 STT change).
    - Brokerage:
        - Equity Delivery (CNC): ₹0
        - Equity Intraday and Futures: 0.03% or ₹20 per executed order, whichever is lower
        - Options: flat ₹20 per executed order
    - STT:
        - Delivery: 0.1% on buy and sell
        - Intraday: 0.025% on sell
        - Futures: 0.05% on sell (from 1 Apr 2026)
        - Options: 0.15% on sell premium (from 1 Apr 2026)
    - NSE transaction charges: equity 0.00307%, futures 0.00183%, options 0.03553% (premium)
    - GST: 18% on (brokerage + SEBI charges + transaction charges)
    - SEBI: ₹10 per crore
    - Stamp duty (buy side): delivery 0.015%, intraday 0.003%, futures 0.002%, options 0.003%
    - DP charges: ₹15.34 per scrip on every delivery sell (₹3.5 CDSL + ₹9.5 Zerodha + ₹2.34 GST)
    """

    EQUITY_TXN_RATE = 0.0000307
    FUTURES_TXN_RATE = 0.0000183
    OPTIONS_TXN_RATE = 0.0003553
    FUTURES_STT_RATE = 0.0005
    OPTIONS_STT_RATE = 0.0015
    DP_CHARGE = 15.34

    # Capital gains (Finance Act 2024): STCG 20%, LTCG 12.5% above ₹1.25 lakh per financial year.
    LTCG_RATE = 0.125
    LTCG_EXEMPTION = 125000.0
    LTCG_HOLDING_DAYS = 365

    @staticmethod
    def _per_order_brokerage(value: float) -> float:
        """0.03% or ₹20 per executed order, whichever is lower."""
        return min(20.0, value * 0.0003)

    @staticmethod
    def calculate_trade_charges(
        buy_value: float,
        sell_value: float,
        is_fno: bool = False,
        is_options: bool = False,
        is_intraday: bool = False,
    ) -> TradeCharges:
        cls = IndianMarketChargesCalculator
        turnover = buy_value + sell_value

        if is_options:
            brokerage = 40.0
            stt = round(sell_value * cls.OPTIONS_STT_RATE, 2)
            exchange_txn = round(turnover * cls.OPTIONS_TXN_RATE, 2)
            stamp_duty = round(buy_value * 0.00003, 2)
            dp_charges = 0.0
        elif is_fno:
            brokerage = cls._per_order_brokerage(buy_value) + cls._per_order_brokerage(sell_value)
            stt = round(sell_value * cls.FUTURES_STT_RATE, 2)
            exchange_txn = round(turnover * cls.FUTURES_TXN_RATE, 2)
            stamp_duty = round(buy_value * 0.00002, 2)
            dp_charges = 0.0
        elif is_intraday:
            brokerage = cls._per_order_brokerage(buy_value) + cls._per_order_brokerage(sell_value)
            stt = round(sell_value * 0.00025, 2)
            exchange_txn = round(turnover * cls.EQUITY_TXN_RATE, 2)
            stamp_duty = round(buy_value * 0.00003, 2)
            dp_charges = 0.0
        else:
            brokerage = 0.0
            stt = round(turnover * 0.001, 2)
            exchange_txn = round(turnover * cls.EQUITY_TXN_RATE, 2)
            stamp_duty = round(buy_value * 0.00015, 2)
            dp_charges = cls.DP_CHARGE if sell_value > 0 else 0.0

        sebi_charges = round(turnover * 0.000001, 2)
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
        equity_stcg_rate: float = 0.20,
        fno_income_tax_rate: float = 0.30,
    ) -> float:
        """Flat tax on net realized gains (no tax on net losses). FnO is business income; equity uses STCG rate."""
        if net_profit_before_tax <= 0:
            return 0.0

        rate = fno_income_tax_rate if is_fno else equity_stcg_rate
        return round(net_profit_before_tax * rate, 2)

    @staticmethod
    def calculate_equity_tax(
        realized_trades: Iterable[Tuple[datetime, int, float]],
        stcg_rate: float = 0.20,
        ltcg_rate: float = LTCG_RATE,
        ltcg_exemption: float = LTCG_EXEMPTION,
    ) -> float:
        """
        Equity delivery tax per financial year (Apr-Mar) from (exit_date, holding_days, net_pnl) tuples.
        Holdings over 365 days are LTCG (12.5% above the yearly exemption); the rest are STCG.
        A short-term loss offsets long-term gains; a long-term loss offsets only long-term gains.
        Loss carry-forward across years and cess/surcharge are not modelled.
        """
        cls = IndianMarketChargesCalculator
        by_fy: Dict[int, Dict[str, float]] = {}
        for exit_date, holding_days, net_pnl in realized_trades:
            fy = exit_date.year if exit_date.month >= 4 else exit_date.year - 1
            bucket = by_fy.setdefault(fy, {"st": 0.0, "lt": 0.0})
            bucket["lt" if holding_days > cls.LTCG_HOLDING_DAYS else "st"] += net_pnl

        total_tax = 0.0
        for bucket in by_fy.values():
            st, lt = bucket["st"], bucket["lt"]
            if st < 0 < lt:
                lt = max(lt + st, 0.0)
                st = 0.0
            total_tax += max(st, 0.0) * stcg_rate + max(lt - ltcg_exemption, 0.0) * ltcg_rate
        return round(total_tax, 2)
