from typing import Optional, Dict, Any, List
from datetime import datetime

from src.strategies.base import TradeSignal, SignalType
from src.risk.risk_manager import RiskManager
from src.execution.paper_broker import PaperBroker, Order
from src.utils.logger import get_logger
from src.utils.notifier import Notifier

logger = get_logger("execution.order_manager")

GTT_LIMIT_BUFFER = 0.995  # GTT sell limit sits 0.5% under the trigger so it can fill


class OrderManager:
    """Dispatches orders to either PaperBroker or Live KiteConnect API."""

    def __init__(
        self,
        mode: str = "paper",
        kite_client: Any = None,
        risk_manager: Optional[RiskManager] = None,
        paper_broker: Optional[PaperBroker] = None,
        notifier: Optional[Notifier] = None,
        exchange: str = "NSE",
        product: str = "CNC",
    ):
        self.mode = mode.lower()
        self.kite = kite_client
        self.risk_manager = risk_manager
        self.paper_broker = paper_broker or PaperBroker()
        self.notifier = notifier or Notifier()
        self.exchange = exchange
        self.product = product

    def execute_signal(self, signal: TradeSignal) -> Optional[Dict[str, Any]]:
        """Processes a trade signal, runs risk validation, and executes."""
        logger.info(f"Processing Signal: {signal.symbol} | {signal.signal_type.value} | Price: ₹{signal.entry_price}")

        if signal.signal_type == SignalType.BUY:
            return self._handle_buy_signal(signal)
        elif signal.signal_type == SignalType.SELL:
            return self._handle_sell_signal(signal)

        return None

    # ------------------------------------------------------------------ live account state
    def fetch_live_holdings(self) -> Dict[str, Dict[str, Any]]:
        """
        Everything the account owns right now, keyed by trading symbol.

        Delivery (CNC) shares live in `kite.holdings()` from the day after purchase (today's buys show up as
        `t1_quantity`) and in `kite.positions()["net"]` on the day of purchase. Both are merged; a symbol found in
        holdings is not counted again from positions. Raises if Kite cannot be reached, so callers never mistake an
        API failure for an empty account.
        """
        if not self.kite:
            raise RuntimeError("Kite client is not connected")

        owned: Dict[str, Dict[str, Any]] = {}
        for h in self.kite.holdings() or []:
            qty = int(h.get("quantity", 0)) + int(h.get("t1_quantity", 0))
            if qty > 0:
                owned[h["tradingsymbol"]] = {
                    "symbol": h["tradingsymbol"],
                    "exchange": h.get("exchange", self.exchange),
                    "product": h.get("product", "CNC"),
                    "quantity": qty,
                    "average_price": float(h.get("average_price", 0.0)),
                    "last_price": float(h.get("last_price", 0.0)),
                }

        for p in (self.kite.positions() or {}).get("net", []):
            qty = int(p.get("quantity", 0))
            sym = p.get("tradingsymbol")
            if qty > 0 and sym and sym not in owned:
                owned[sym] = {
                    "symbol": sym,
                    "exchange": p.get("exchange", self.exchange),
                    "product": p.get("product", "CNC"),
                    "quantity": qty,
                    "average_price": float(p.get("average_price", p.get("buy_price", 0.0))),
                    "last_price": float(p.get("last_price", 0.0)),
                }
        return owned

    def get_open_positions(self) -> Dict[str, Any]:
        """Open positions keyed by symbol (paper broker positions or merged live holdings)."""
        if self.mode == "live":
            if not self.kite:
                return {}
            try:
                return self.fetch_live_holdings()
            except Exception as e:
                logger.error(f"Failed to fetch live holdings: {e}")
                return {}
        return self.paper_broker.positions

    def fetch_live_cash(self) -> float:
        margins = self.kite.margins(segment="equity")
        return float(margins.get("net", 0.0))

    def _live_ltp(self, symbol: str, fallback: float) -> float:
        try:
            key = f"{self.exchange}:{symbol}"
            return float(self.kite.ltp([key])[key]["last_price"])
        except Exception:
            return fallback

    # ------------------------------------------------------------------ order handling
    def _handle_buy_signal(self, signal: TradeSignal) -> Optional[Dict[str, Any]]:
        if self.mode == "live":
            try:
                held = self.fetch_live_holdings()
                available_cash: Optional[float] = self.fetch_live_cash()
            except Exception as e:
                logger.error(f"Buy for {signal.symbol} aborted, cannot read live account state: {e}")
                return None
        else:
            held = self.paper_broker.positions
            available_cash = self.paper_broker.cash

        if signal.symbol in held:
            logger.warning(f"Buy for {signal.symbol} skipped: position already open.")
            return None

        if self.risk_manager:
            check = self.risk_manager.calculate_position_size(
                entry_price=signal.entry_price,
                stop_loss=signal.stop_loss,
                target_price=signal.target_price,
                current_open_positions=len(held),
                available_cash=available_cash,
            )
            if not check.is_allowed:
                logger.warning(f"Buy order rejected by Risk Manager: {check.reason}")
                return None
            quantity = check.quantity
        else:
            quantity = 1

        if self.mode == "live":
            return self._place_live_order(
                symbol=signal.symbol,
                transaction_type="BUY",
                quantity=quantity,
                price=signal.entry_price,
                stop_loss=signal.stop_loss,
                target_price=signal.target_price,
            )

        order = self.paper_broker.place_buy_order(
            symbol=signal.symbol,
            quantity=quantity,
            price=signal.entry_price,
            stop_loss=signal.stop_loss,
            target_price=signal.target_price,
            product=self.product,
            timestamp=signal.timestamp,
        )
        if order.status != "COMPLETE":
            return {"status": order.status, "reason": order.reason, "quantity": 0, "price": order.price}

        self.notifier.send_message(
            f"🟢 <b>[PAPER BUY]</b> {signal.symbol}\n"
            f"Qty: {order.quantity} @ ₹{order.price:.2f}\n"
            f"SL: ₹{signal.stop_loss:.2f} | Target: ₹{signal.target_price:.2f}\n"
            f"Reason: {signal.reason}"
        )
        return {"status": order.status, "order_id": order.order_id, "quantity": order.quantity, "price": order.price}

    def _handle_sell_signal(self, signal: TradeSignal) -> Optional[Dict[str, Any]]:
        if self.mode == "live":
            try:
                held = self.fetch_live_holdings().get(signal.symbol)
            except Exception as e:
                logger.error(f"Sell for {signal.symbol} aborted, cannot read live account state: {e}")
                return None
            if not held:
                logger.info(f"Sell for {signal.symbol} skipped: nothing held.")
                return None
            self.cancel_live_gtts(signal.symbol)
            return self._place_live_order(
                symbol=signal.symbol,
                transaction_type="SELL",
                quantity=held["quantity"],
                price=signal.entry_price,
            )

        order = self.paper_broker.place_sell_order(
            symbol=signal.symbol,
            price=signal.entry_price,
            reason=signal.reason,
            timestamp=signal.timestamp,
        )
        if order:
            self.notifier.send_message(
                f"🔴 <b>[PAPER SELL]</b> {signal.symbol}\n"
                f"Qty: {order.quantity} @ ₹{order.price:.2f}\n"
                f"P&L: ₹{order.pnl:+.2f}\n"
                f"Reason: {signal.reason}"
            )
            return {"status": order.status, "order_id": order.order_id, "pnl": order.pnl}
        return None

    def _place_live_order(
        self,
        symbol: str,
        transaction_type: str,
        quantity: Optional[int],
        price: float,
        stop_loss: float = 0.0,
        target_price: float = 0.0,
        exchange: Optional[str] = None,
        product: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Executes live order on Kite."""
        if not self.kite:
            logger.error("Live execution requested but Kite client is not connected!")
            return None
        if not quantity or quantity <= 0:
            logger.error(f"Live {transaction_type} for {symbol} refused: invalid quantity {quantity}.")
            return None

        exchange = exchange or self.exchange
        product_name = (product or self.product).upper()
        try:
            tt = self.kite.TRANSACTION_TYPE_BUY if transaction_type == "BUY" else self.kite.TRANSACTION_TYPE_SELL
            product_type = self.kite.PRODUCT_CNC if product_name == "CNC" else self.kite.PRODUCT_MIS

            logger.info(f"Placing LIVE {tt} order for {symbol} | Qty: {quantity}")
            order_id = self.kite.place_order(
                variety=self.kite.VARIETY_REGULAR,
                exchange=exchange,
                tradingsymbol=symbol,
                transaction_type=tt,
                quantity=quantity,
                order_type=self.kite.ORDER_TYPE_MARKET,
                product=product_type,
            )

            # Automatically place GTT Stop-Loss trigger on Zerodha Cloud
            if stop_loss > 0 and transaction_type == "BUY":
                try:
                    self.kite.place_gtt(
                        trigger_type=self.kite.GTT_TYPE_SINGLE,
                        tradingsymbol=symbol,
                        exchange=exchange,
                        trigger_values=[round(stop_loss, 2)],
                        last_price=self._live_ltp(symbol, price),
                        orders=[
                            {
                                "transaction_type": self.kite.TRANSACTION_TYPE_SELL,
                                "quantity": quantity,
                                "order_type": self.kite.ORDER_TYPE_LIMIT,
                                "product": product_type,
                                "price": round(stop_loss * GTT_LIMIT_BUFFER, 2),
                            }
                        ],
                    )
                    logger.info(f"Zerodha GTT Stop-Loss order set on cloud for {symbol} at ₹{stop_loss:.2f}")
                except Exception as gtt_e:
                    logger.error(f"Failed to attach cloud GTT for {symbol}: {gtt_e}")
                    self.notifier.send_message(
                        f"⚠️ <b>[UNPROTECTED POSITION]</b> {symbol} bought but GTT stop-loss failed: {gtt_e}",
                        level="ERROR",
                    )

            self.notifier.send_message(
                f"🚀 <b>[LIVE ORDER PLACED]</b> {symbol} {transaction_type}\n"
                f"Qty: {quantity} | Order ID: {order_id} | SL: ₹{stop_loss:.2f}"
            )
            return {"status": "SUBMITTED", "order_id": order_id, "quantity": quantity, "price": price}
        except Exception as e:
            logger.error(f"Live order failed: {e}")
            self.notifier.send_message(f"❌ <b>[ORDER FAILED]</b> {symbol}: {e}", level="ERROR")
            return None

    def place_market_order(self, symbol: str, side: str, quantity: int, price: float) -> Optional[Dict[str, Any]]:
        """Live CNC market order without a stop-loss GTT (used by the momentum rotation)."""
        return self._place_live_order(symbol=symbol, transaction_type=side, quantity=quantity, price=price)

    # ------------------------------------------------------------------ GTT management
    def _active_gtt(self, symbol: str) -> Optional[Dict[str, Any]]:
        for g in self.kite.get_gtts() or []:
            condition = g.get("condition", {})
            if condition.get("tradingsymbol") == symbol and g.get("status") == "active":
                return g
        return None

    def modify_live_gtt_stop_loss(
        self,
        symbol: str,
        new_stop_loss: float,
        last_price: float,
        quantity: int,
    ) -> bool:
        """
        Raises the cloud GTT stop-loss for `symbol`. Never lowers it: if the new level is not above the
        trigger already on Zerodha's servers (or not below the last price), nothing is sent.
        """
        if not self.kite or self.mode != "live":
            return False

        try:
            target_gtt = self._active_gtt(symbol)
            if not target_gtt:
                logger.warning(f"No active GTT found for {symbol}; stop-loss not modified.")
                return False

            trigger_values = target_gtt.get("condition", {}).get("trigger_values") or [0.0]
            current_trigger = float(trigger_values[0])
            if new_stop_loss <= current_trigger or new_stop_loss >= last_price:
                return False

            product_type = self.kite.PRODUCT_CNC if self.product.upper() == "CNC" else self.kite.PRODUCT_MIS
            self.kite.modify_gtt(
                trigger_id=target_gtt.get("id"),
                trigger_type=self.kite.GTT_TYPE_SINGLE,
                tradingsymbol=symbol,
                exchange=self.exchange,
                trigger_values=[round(new_stop_loss, 2)],
                last_price=last_price,
                orders=[
                    {
                        "transaction_type": self.kite.TRANSACTION_TYPE_SELL,
                        "quantity": quantity,
                        "order_type": self.kite.ORDER_TYPE_LIMIT,
                        "product": product_type,
                        "price": round(new_stop_loss * GTT_LIMIT_BUFFER, 2),
                    }
                ],
            )
            logger.info(f"Raised Zerodha cloud GTT stop for {symbol}: ₹{current_trigger:.2f} -> ₹{new_stop_loss:.2f}")
            return True
        except Exception as e:
            logger.warning(f"Could not update cloud GTT for {symbol}: {e}")
            return False

    def cancel_live_gtts(self, symbol: str) -> int:
        """Deletes every active GTT for `symbol` (call before selling so a stale trigger cannot fire later)."""
        if not self.kite:
            return 0
        cancelled = 0
        try:
            for g in self.kite.get_gtts() or []:
                condition = g.get("condition", {})
                if condition.get("tradingsymbol") == symbol and g.get("status") == "active":
                    self.kite.delete_gtt(g.get("id"))
                    cancelled += 1
        except Exception as e:
            logger.warning(f"Could not cancel GTTs for {symbol}: {e}")
        return cancelled
