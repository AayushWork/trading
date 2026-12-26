"""Test doubles shared by the live-trading tests. Nothing here talks to the network or to Zerodha."""
from typing import Any, Dict, List, Optional


class FakeKite:
    """Minimal stand-in for kiteconnect.KiteConnect that records every call it receives."""

    TRANSACTION_TYPE_BUY = "BUY"
    TRANSACTION_TYPE_SELL = "SELL"
    PRODUCT_CNC = "CNC"
    PRODUCT_MIS = "MIS"
    VARIETY_REGULAR = "regular"
    ORDER_TYPE_MARKET = "MARKET"
    ORDER_TYPE_LIMIT = "LIMIT"
    GTT_TYPE_SINGLE = "single"

    def __init__(
        self,
        holdings: Optional[List[Dict[str, Any]]] = None,
        positions: Optional[List[Dict[str, Any]]] = None,
        gtts: Optional[List[Dict[str, Any]]] = None,
        cash: float = 100000.0,
        ltp: Optional[Dict[str, float]] = None,
    ):
        self._holdings = holdings or []
        self._positions = positions or []
        self._gtts = gtts or []
        self._cash = cash
        self._ltp = ltp or {}
        self.orders: List[Dict[str, Any]] = []
        self.placed_gtts: List[Dict[str, Any]] = []
        self.modified_gtts: List[Dict[str, Any]] = []
        self.deleted_gtts: List[Any] = []
        self.fail_place_gtt = False
        self.fail_place_order = False

    def holdings(self):
        return self._holdings

    def positions(self):
        return {"net": self._positions, "day": []}

    def margins(self, segment=None):
        return {"net": self._cash}

    def profile(self):
        return {"user_id": "TEST", "user_name": "Test User"}

    def ltp(self, instruments):
        return {k: {"last_price": self._ltp[k.split(":")[1]]} for k in instruments if k.split(":")[1] in self._ltp}

    def place_order(self, **kwargs):
        if self.fail_place_order:
            raise RuntimeError("order rejected")
        self.orders.append(kwargs)
        return f"ORD{len(self.orders)}"

    def get_gtts(self):
        return self._gtts

    def place_gtt(self, **kwargs):
        if self.fail_place_gtt:
            raise RuntimeError("gtt unavailable")
        self.placed_gtts.append(kwargs)
        return {"trigger_id": 1}

    def modify_gtt(self, trigger_id, trigger_type, tradingsymbol, exchange, trigger_values, last_price, orders):
        # Same signature as kiteconnect.KiteConnect.modify_gtt: any other kwarg name raises TypeError.
        self.modified_gtts.append(
            {"trigger_id": trigger_id, "trigger_values": trigger_values, "last_price": last_price, "orders": orders}
        )
        return {"trigger_id": trigger_id}

    def delete_gtt(self, trigger_id):
        self.deleted_gtts.append(trigger_id)
        return {"trigger_id": trigger_id}


class RecordingNotifier:
    def __init__(self):
        self.messages: List[str] = []

    def send_message(self, message: str, level: str = "INFO"):
        self.messages.append(message)


def active_gtt(symbol: str, trigger: float, gtt_id: int = 1) -> Dict[str, Any]:
    return {"id": gtt_id, "status": "active", "condition": {"tradingsymbol": symbol, "trigger_values": [trigger]}}
