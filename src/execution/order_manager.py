from typing import Optional, Dict, Any, List
from datetime import datetime

from src.strategies.base import TradeSignal, SignalType
from src.risk.risk_manager import RiskManager
from src.execution.paper_broker import PaperBroker, Order
from src.utils.logger import get_logger
from src.utils.notifier import Notifier

logger = get_logger("execution.order_manager")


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

    def _handle_buy_signal(self, signal: TradeSignal) -> Optional[Dict[str, Any]]:
        # Count open positions
        open_pos_count = len(self.get_open_positions())

        # Validate with Risk Manager
        if self.risk_manager:
            check = self.risk_manager.calculate_position_size(
                entry_price=signal.entry_price,
                stop_loss=signal.stop_loss,
                target_price=signal.target_price,
                current_open_positions=open_pos_count,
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
        else:
            # Paper execution
            order = self.paper_broker.place_buy_order(
                symbol=signal.symbol,
                quantity=quantity,
                price=signal.entry_price,
                stop_loss=signal.stop_loss,
                target_price=signal.target_price,
                product=self.product,
                timestamp=signal.timestamp,
            )
            self.notifier.send_message(
                f"🟢 <b>[PAPER BUY]</b> {signal.symbol}\n"
                f"Qty: {quantity} @ ₹{order.price:.2f}\n"
                f"SL: ₹{signal.stop_loss:.2f} | Target: ₹{signal.target_price:.2f}\n"
                f"Reason: {signal.reason}"
            )
            return {"status": order.status, "order_id": order.order_id, "quantity": quantity, "price": order.price}

    def _handle_sell_signal(self, signal: TradeSignal) -> Optional[Dict[str, Any]]:
        if self.mode == "live":
            return self._place_live_order(
                symbol=signal.symbol,
                transaction_type="SELL",
                quantity=None,
                price=signal.entry_price,
            )
        else:
            order = self.paper_broker.place_sell_order(
                symbol=signal.symbol,
                price=signal.entry_price,
                product=self.product,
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
    ) -> Optional[Dict[str, Any]]:
        """Executes live order on Kite."""
        if not self.kite:
            logger.error("Live execution requested but Kite client is not connected!")
            return None

        try:
            tradingsymbol = symbol
            tt = self.kite.TRANSACTION_TYPE_BUY if transaction_type == "BUY" else self.kite.TRANSACTION_TYPE_SELL
            product_type = (
                self.kite.PRODUCT_CNC if self.product.upper() == "CNC" else self.kite.PRODUCT_MIS
            )

            logger.info(f"Placing LIVE {tt} order for {tradingsymbol} | Qty: {quantity}")
            order_id = self.kite.place_order(
                variety=self.kite.VARIETY_REGULAR,
                exchange=self.exchange,
                tradingsymbol=tradingsymbol,
                transaction_type=tt,
                quantity=quantity,
                order_type=self.kite.ORDER_TYPE_MARKET,
                product=product_type,
            )

            # Automatically place GTT Stop-Loss trigger on Zerodha Cloud
            if stop_loss > 0 and transaction_type == "BUY" and quantity and quantity > 0:
                try:
                    self.kite.place_gtt(
                        trigger_type=self.kite.GTT_TYPE_SINGLE,
                        tradingsymbol=tradingsymbol,
                        exchange=self.exchange,
                        trigger_values=[round(stop_loss, 2)],
                        last_price=price,
                        orders=[
                            {
                                "transaction_type": self.kite.TRANSACTION_TYPE_SELL,
                                "quantity": quantity,
                                "order_type": self.kite.ORDER_TYPE_LIMIT,
                                "product": product_type,
                                "price": round(stop_loss * 0.995, 2),  # 0.5% limit buffer for guaranteed fill
                            }
                        ],
                    )
                    logger.info(f"Zerodha GTT Stop-Loss order set on cloud for {symbol} at ₹{stop_loss:.2f}")
                except Exception as gtt_e:
                    logger.warning(f"Failed to attach cloud GTT for {symbol}: {gtt_e}")

            self.notifier.send_message(
                f"🚀 <b>[LIVE ORDER PLACED]</b> {symbol} {transaction_type}\n"
                f"Qty: {quantity} | Order ID: {order_id} | SL: ₹{stop_loss:.2f}"
            )
            return {"status": "SUBMITTED", "order_id": order_id, "quantity": quantity, "price": price}
        except Exception as e:
            logger.error(f"Live order failed: {e}")
            self.notifier.send_message(f"❌ <b>[ORDER FAILED]</b> {symbol}: {e}", level="ERROR")
            return None

    def modify_live_gtt_stop_loss(
        self,
        symbol: str,
        new_stop_loss: float,
        last_price: float,
        quantity: int,
    ) -> bool:
        """Modifies existing cloud GTT stop-loss trigger price on Zerodha servers."""
        if not self.kite or self.mode != "live":
            return False

        try:
            gtts = self.kite.get_gtts()
            target_gtt = None
            for g in gtts:
                condition = g.get("condition", {})
                if condition.get("tradingsymbol") == symbol and g.get("status") == "active":
                    target_gtt = g
                    break

            if target_gtt:
                trigger_id = target_gtt.get("id")
                product_type = self.kite.PRODUCT_CNC if self.product.upper() == "CNC" else self.kite.PRODUCT_MIS
                self.kite.modify_gtt(
                    trigger_id=trigger_id,
                    type=self.kite.GTT_TYPE_SINGLE,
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
                            "price": round(new_stop_loss * 0.995, 2),
                        }
                    ],
                )
                logger.info(f"Updated Zerodha cloud GTT Stop-Loss for {symbol} to ₹{new_stop_loss:.2f}")
                return True
        except Exception as e:
            logger.warning(f"Could not update cloud GTT for {symbol}: {e}")
        return False

    def get_open_positions(self) -> Dict[str, Any]:
        if self.mode == "live" and self.kite:
            try:
                positions = self.kite.positions()
                return positions.get("net", [])
            except Exception as e:
                logger.error(f"Failed to fetch live positions: {e}")
                return {}
        return self.paper_broker.positions
