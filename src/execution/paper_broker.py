from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional
import uuid

from src.execution.charges_calculator import IndianMarketChargesCalculator
from src.utils.logger import get_logger

logger = get_logger("execution.paper_broker")


@dataclass
class Position:
    symbol: str
    quantity: int
    entry_price: float
    current_price: float
    stop_loss: float
    target_price: float
    entry_time: datetime
    position_type: str = "LONG"  # "LONG" or "SHORT"
    product: str = "CNC"
    leverage: float = 1.0
    trailing_enabled: bool = True  # False for rank-based exits (momentum rotation)

    @property
    def unrealized_pnl(self) -> float:
        if self.position_type == "SHORT":
            return (self.entry_price - self.current_price) * self.quantity * self.leverage
        return (self.current_price - self.entry_price) * self.quantity * self.leverage

    @property
    def return_pct(self) -> float:
        if self.entry_price <= 0:
            return 0.0
        if self.position_type == "SHORT":
            return ((self.entry_price - self.current_price) / self.entry_price) * 100.0 * self.leverage
        return ((self.current_price - self.entry_price) / self.entry_price) * 100.0 * self.leverage


@dataclass
class Order:
    order_id: str
    symbol: str
    transaction_type: str  # BUY, SELL, SHORT, COVER
    quantity: int
    price: float
    order_type: str  # MARKET or LIMIT
    product: str
    status: str  # COMPLETE, REJECTED, CANCELLED
    timestamp: datetime
    pnl: float = 0.0
    charges: float = 0.0
    reason: str = ""
    holding_days: int = 0


class PaperBroker:
    """Simulates realistic broker order execution with Long, Short, and FnO Leverage support."""

    def __init__(
        self,
        initial_capital: float = 100000.0,
        slippage_pct: float = 0.05,
        is_fno: bool = False,
        is_options: bool = False,
        is_intraday: bool = False,
    ):
        self.initial_capital = initial_capital
        self.cash = initial_capital
        self.slippage_pct = slippage_pct
        self.is_fno = is_fno
        self.is_options = is_options
        self.is_intraday = is_intraday
        self.positions: Dict[str, Position] = {}
        self.order_history: List[Order] = []
        self.total_realized_pnl = 0.0
        self.total_charges_paid = 0.0

    @property
    def portfolio_value(self) -> float:
        open_val = 0.0
        for pos in self.positions.values():
            if pos.position_type == "SHORT":
                margin_locked = (pos.entry_price * pos.quantity)
                open_val += margin_locked + pos.unrealized_pnl
            else:
                margin_locked = (pos.current_price * pos.quantity)
                open_val += margin_locked
        return self.cash + open_val

    @property
    def unrealized_pnl(self) -> float:
        return sum(pos.unrealized_pnl for pos in self.positions.values())

    def place_buy_order(
        self,
        symbol: str,
        quantity: int,
        price: float,
        stop_loss: float,
        target_price: float = 0.0,
        product: str = "CNC",
        leverage: float = 1.0,
        timestamp: Optional[datetime] = None,
        trailing_enabled: bool = True,
    ) -> Order:
        timestamp = timestamp or datetime.now()
        order_id = f"PAPER_{uuid.uuid4().hex[:8].upper()}"

        if symbol in self.positions:
            order = Order(
                order_id=order_id,
                symbol=symbol,
                transaction_type="BUY",
                quantity=0,
                price=price,
                order_type="MARKET",
                product=product,
                status="REJECTED",
                timestamp=timestamp,
                reason="Position already open",
            )
            self.order_history.append(order)
            return order

        fill_price = round(price * (1.0 + (self.slippage_pct / 100.0)), 2)
        total_cost = fill_price * quantity

        if total_cost > self.cash:
            # Scale quantity to available cash
            quantity = int(self.cash / fill_price)
            if quantity <= 0:
                order = Order(
                    order_id=order_id,
                    symbol=symbol,
                    transaction_type="BUY",
                    quantity=0,
                    price=price,
                    order_type="MARKET",
                    product=product,
                    status="REJECTED",
                    timestamp=timestamp,
                    reason="Insufficient cash balance",
                )
                self.order_history.append(order)
                return order
            total_cost = fill_price * quantity

        self.cash -= total_cost
        self.positions[symbol] = Position(
            symbol=symbol,
            quantity=quantity,
            entry_price=fill_price,
            current_price=fill_price,
            stop_loss=stop_loss,
            target_price=target_price,
            entry_time=timestamp,
            position_type="LONG",
            product=product,
            leverage=leverage,
            trailing_enabled=trailing_enabled,
        )

        order = Order(
            order_id=order_id,
            symbol=symbol,
            transaction_type="BUY",
            quantity=quantity,
            price=fill_price,
            order_type="MARKET",
            product=product,
            status="COMPLETE",
            timestamp=timestamp,
            reason="Filled Long",
        )
        self.order_history.append(order)
        return order

    def place_short_order(
        self,
        symbol: str,
        quantity: int,
        price: float,
        stop_loss: float,
        target_price: float = 0.0,
        product: str = "MIS",
        leverage: float = 1.0,
        timestamp: Optional[datetime] = None,
    ) -> Order:
        """Places a SHORT order (profits when price drops)."""
        timestamp = timestamp or datetime.now()
        order_id = f"PAPER_{uuid.uuid4().hex[:8].upper()}"

        fill_price = round(price * (1.0 - (self.slippage_pct / 100.0)), 2)
        margin_required = fill_price * quantity

        if margin_required > self.cash:
            quantity = int(self.cash / fill_price)
            if quantity <= 0:
                order = Order(
                    order_id=order_id,
                    symbol=symbol,
                    transaction_type="SHORT",
                    quantity=0,
                    price=price,
                    order_type="MARKET",
                    product=product,
                    status="REJECTED",
                    timestamp=timestamp,
                    reason="Insufficient margin for short",
                )
                self.order_history.append(order)
                return order
            margin_required = fill_price * quantity

        self.cash -= margin_required
        self.positions[symbol] = Position(
            symbol=symbol,
            quantity=quantity,
            entry_price=fill_price,
            current_price=fill_price,
            stop_loss=stop_loss,
            target_price=target_price,
            entry_time=timestamp,
            position_type="SHORT",
            product=product,
            leverage=leverage,
        )

        order = Order(
            order_id=order_id,
            symbol=symbol,
            transaction_type="SHORT",
            quantity=quantity,
            price=fill_price,
            order_type="MARKET",
            product=product,
            status="COMPLETE",
            timestamp=timestamp,
            reason="Filled Short",
        )
        self.order_history.append(order)
        return order

    def place_sell_order(
        self,
        symbol: str,
        price: float = 0.0,
        reason: str = "Exit Signal",
        timestamp: Optional[datetime] = None,
    ) -> Optional[Order]:
        """Closes an open LONG or SHORT position."""
        if symbol not in self.positions:
            return None

        pos = self.positions[symbol]
        timestamp = timestamp or datetime.now()
        order_id = f"PAPER_{uuid.uuid4().hex[:8].upper()}"

        buy_val = pos.entry_price * pos.quantity
        fill_price = round(price * (1.0 + (self.slippage_pct / 100.0)), 2) if (pos.position_type == "SHORT" and price > 0) else (round(price * (1.0 - (self.slippage_pct / 100.0)), 2) if price > 0 else pos.current_price)
        sell_val = fill_price * pos.quantity

        # Calculate exact statutory & brokerage charges for the round-trip trade
        trade_charges = IndianMarketChargesCalculator.calculate_trade_charges(
            buy_value=buy_val,
            sell_value=sell_val,
            is_fno=self.is_fno,
            is_options=self.is_options,
            is_intraday=self.is_intraday,
        )
        charge_amt = trade_charges.total_charges
        self.total_charges_paid += charge_amt

        if pos.position_type == "SHORT":
            # Covering Short
            realized = (pos.entry_price - fill_price) * pos.quantity * pos.leverage
            margin_returned = (pos.entry_price * pos.quantity) + realized - charge_amt
            self.cash += margin_returned
            self.total_realized_pnl += realized
            tx_type = "COVER"
        else:
            # Selling Long
            realized = (fill_price - pos.entry_price) * pos.quantity * pos.leverage
            proceeds = (fill_price * pos.quantity) - charge_amt
            self.cash += proceeds
            self.total_realized_pnl += realized
            tx_type = "SELL"

        del self.positions[symbol]
        try:
            holding_days = max((timestamp - pos.entry_time).days, 0)
        except TypeError:
            holding_days = 0

        order = Order(
            order_id=order_id,
            symbol=symbol,
            transaction_type=tx_type,
            quantity=pos.quantity,
            price=fill_price,
            order_type="MARKET",
            product=pos.product,
            status="COMPLETE",
            timestamp=timestamp,
            pnl=round(realized, 2),
            charges=round(charge_amt, 2),
            reason=reason,
            holding_days=holding_days,
        )
        self.order_history.append(order)
        return order

    def update_market_price(
        self,
        symbol: str,
        price: float,
        timestamp: Optional[datetime] = None,
        trailing_sl_pnl_pct: float = 0.08,  # 8% trailing buffer to give trends room to breathe
    ):
        """Updates open position LTP and checks if wide trailing SL is hit."""
        if symbol not in self.positions:
            return

        pos = self.positions[symbol]
        pos.current_price = price
        timestamp = timestamp or datetime.now()

        # Wide trailing stop for multibagger runs
        if pos.position_type == "LONG":
            if pos.trailing_enabled and price > pos.entry_price * 1.10:  # Only start trailing after 10% gain
                trail_level = round(price * (1.0 - trailing_sl_pnl_pct), 2)
                if trail_level > pos.stop_loss:
                    pos.stop_loss = trail_level

            if pos.stop_loss > 0 and price <= pos.stop_loss:
                self.place_sell_order(symbol, price=price, reason="Trailing SL Hit", timestamp=timestamp)
                return

            if pos.target_price > 0 and price >= pos.target_price:
                self.place_sell_order(symbol, price=price, reason="Target Hit", timestamp=timestamp)
                return

        elif pos.position_type == "SHORT":
            if price < pos.entry_price * 0.90:  # Only start trailing after 10% drop
                trail_level = round(price * (1.0 + trailing_sl_pnl_pct), 2)
                if pos.stop_loss == 0 or trail_level < pos.stop_loss:
                    pos.stop_loss = trail_level

            if pos.stop_loss > 0 and price >= pos.stop_loss:
                self.place_sell_order(symbol, price=price, reason="Short Trailing SL Hit", timestamp=timestamp)
                return
