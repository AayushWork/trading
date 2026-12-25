from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional
import uuid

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
    product: str = "CNC"

    @property
    def unrealized_pnl(self) -> float:
        return (self.current_price - self.entry_price) * self.quantity

    @property
    def return_pct(self) -> float:
        if self.entry_price <= 0:
            return 0.0
        return ((self.current_price - self.entry_price) / self.entry_price) * 100.0


@dataclass
class Order:
    order_id: str
    symbol: str
    transaction_type: str  # BUY or SELL
    quantity: int
    price: float
    order_type: str  # MARKET or LIMIT
    product: str
    status: str  # COMPLETE, REJECTED, CANCELLED
    timestamp: datetime
    pnl: float = 0.0
    reason: str = ""


class PaperBroker:
    """Simulates realistic broker order execution, portfolio ledger, and trade life-cycle."""

    def __init__(self, initial_capital: float = 100000.0, slippage_pct: float = 0.05):
        self.initial_capital = initial_capital
        self.cash = initial_capital
        self.slippage_pct = slippage_pct
        self.positions: Dict[str, Position] = {}
        self.order_history: List[Order] = []
        self.total_realized_pnl = 0.0

    @property
    def portfolio_value(self) -> float:
        open_positions_val = sum(pos.quantity * pos.current_price for pos in self.positions.values())
        return self.cash + open_positions_val

    @property
    def unrealized_pnl(self) -> float:
        return sum(pos.unrealized_pnl for pos in self.positions.values())

    def place_buy_order(
        self,
        symbol: str,
        quantity: int,
        price: float,
        stop_loss: float,
        target_price: float,
        product: str = "CNC",
        timestamp: Optional[datetime] = None,
    ) -> Order:
        timestamp = timestamp or datetime.now()
        order_id = f"PAPER_{uuid.uuid4().hex[:8].upper()}"

        # Apply slippage on market execution
        fill_price = round(price * (1.0 + (self.slippage_pct / 100.0)), 2)
        total_cost = fill_price * quantity

        if total_cost > self.cash:
            logger.warning(
                f"[PAPER] Order rejected: Insufficient funds. Required: ₹{total_cost:.2f}, Cash: ₹{self.cash:.2f}"
            )
            order = Order(
                order_id=order_id,
                symbol=symbol,
                transaction_type="BUY",
                quantity=quantity,
                price=price,
                order_type="MARKET",
                product=product,
                status="REJECTED",
                timestamp=timestamp,
                reason="Insufficient cash balance",
            )
            self.order_history.append(order)
            return order

        # Deduct cash and create/add to position
        self.cash -= total_cost
        if symbol in self.positions:
            existing = self.positions[symbol]
            new_qty = existing.quantity + quantity
            avg_price = ((existing.quantity * existing.entry_price) + total_cost) / new_qty
            self.positions[symbol] = Position(
                symbol=symbol,
                quantity=new_qty,
                entry_price=round(avg_price, 2),
                current_price=fill_price,
                stop_loss=stop_loss,
                target_price=target_price,
                entry_time=timestamp,
                product=product,
            )
        else:
            self.positions[symbol] = Position(
                symbol=symbol,
                quantity=quantity,
                entry_price=fill_price,
                current_price=fill_price,
                stop_loss=stop_loss,
                target_price=target_price,
                entry_time=timestamp,
                product=product,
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
            reason="Filled",
        )
        self.order_history.append(order)
        logger.info(
            f"[PAPER BUY] {symbol} | Qty: {quantity} | Price: ₹{fill_price:.2f} | SL: ₹{stop_loss:.2f} | Target: ₹{target_price:.2f}"
        )
        return order

    def place_sell_order(
        self,
        symbol: str,
        quantity: Optional[int] = None,
        price: float = 0.0,
        product: str = "CNC",
        reason: str = "Exit Signal",
        timestamp: Optional[datetime] = None,
    ) -> Optional[Order]:
        if symbol not in self.positions:
            logger.warning(f"[PAPER] Cannot sell {symbol}: No open position.")
            return None

        pos = self.positions[symbol]
        sell_qty = quantity or pos.quantity
        timestamp = timestamp or datetime.now()
        order_id = f"PAPER_{uuid.uuid4().hex[:8].upper()}"

        # Apply slippage
        fill_price = round(price * (1.0 - (self.slippage_pct / 100.0)), 2) if price > 0 else pos.current_price
        realized = (fill_price - pos.entry_price) * sell_qty
        proceeds = fill_price * sell_qty

        self.cash += proceeds
        self.total_realized_pnl += realized

        if sell_qty >= pos.quantity:
            del self.positions[symbol]
        else:
            pos.quantity -= sell_qty

        order = Order(
            order_id=order_id,
            symbol=symbol,
            transaction_type="SELL",
            quantity=sell_qty,
            price=fill_price,
            order_type="MARKET",
            product=product,
            status="COMPLETE",
            timestamp=timestamp,
            pnl=round(realized, 2),
            reason=reason,
        )
        self.order_history.append(order)
        logger.info(
            f"[PAPER SELL] {symbol} | Qty: {sell_qty} | Price: ₹{fill_price:.2f} | P&L: ₹{realized:+.2f} ({reason})"
        )
        return order

    def update_market_price(
        self,
        symbol: str,
        price: float,
        timestamp: Optional[datetime] = None,
        trail_sl: bool = True,
        trailing_atr: float = 0.0,
    ):
        """Updates open position LTP, trails stop loss, and checks if SL or Target is hit."""
        if symbol not in self.positions:
            return

        pos = self.positions[symbol]
        pos.current_price = price
        timestamp = timestamp or datetime.now()

        # Trailing stop loss: as price increases, trail stop loss upward
        if trail_sl and price > pos.entry_price:
            if trailing_atr > 0:
                potential_sl = round(price - (1.5 * trailing_atr), 2)
            else:
                initial_risk = pos.entry_price - pos.stop_loss if pos.stop_loss > 0 else (0.05 * pos.entry_price)
                potential_sl = round(price - initial_risk, 2)

            if potential_sl > pos.stop_loss:
                pos.stop_loss = potential_sl

        # Check Stop Loss hit
        if pos.stop_loss > 0 and price <= pos.stop_loss:
            logger.info(f"[PAPER] {symbol} Stop-Loss hit at ₹{price:.2f} (SL: ₹{pos.stop_loss:.2f})")
            self.place_sell_order(symbol, price=price, reason="Trailing SL Hit", timestamp=timestamp)
            return

        # Check Target hit (if target is set)
        if pos.target_price > 0 and price >= pos.target_price:
            logger.info(f"[PAPER] {symbol} Target hit at ₹{price:.2f} (Target: ₹{pos.target_price:.2f})")
            self.place_sell_order(symbol, price=price, reason="Target Hit", timestamp=timestamp)
            return
