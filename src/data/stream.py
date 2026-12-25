import threading
from typing import List, Callable, Dict, Any, Optional
from datetime import datetime

try:
    from kiteconnect import KiteTicker
except ImportError:
    KiteTicker = None

from src.utils.logger import get_logger

logger = get_logger("data.stream")


class MarketDataStreamer:
    """Manages real-time WebSocket tick streaming via KiteTicker."""

    def __init__(
        self,
        api_key: str,
        access_token: str,
        instrument_tokens: List[int],
        on_ticks_callback: Optional[Callable[[List[Dict[str, Any]]], None]] = None,
    ):
        self.api_key = api_key
        self.access_token = access_token
        self.instrument_tokens = instrument_tokens
        self.on_ticks_callback = on_ticks_callback
        self.kws: Optional[KiteTicker] = None
        self.latest_ticks: Dict[int, Dict[str, Any]] = {}
        self.is_connected = False
        self._thread: Optional[threading.Thread] = None

    def start(self, threaded: bool = True):
        """Connects to KiteTicker and subscribes to instrument tokens."""
        if KiteTicker is None:
            logger.warning("kiteconnect package not available for KiteTicker.")
            return

        if not self.api_key or not self.access_token:
            logger.error("API Key and Access Token are required to start streamer.")
            return

        self.kws = KiteTicker(api_key=self.api_key, access_token=self.access_token)

        self.kws.on_ticks = self._on_ticks
        self.kws.on_connect = self._on_connect
        self.kws.on_close = self._on_close
        self.kws.on_error = self._on_error
        self.kws.on_reconnect = self._on_reconnect

        logger.info(f"Connecting KiteTicker for {len(self.instrument_tokens)} instruments...")
        if threaded:
            self.kws.connect(threaded=True)
        else:
            self.kws.connect()

    def _on_connect(self, ws, response):
        logger.info("Kite WebSocket connected successfully.")
        self.is_connected = True
        if self.instrument_tokens:
            ws.subscribe(self.instrument_tokens)
            ws.set_mode(ws.MODE_FULL, self.instrument_tokens)
            logger.info(f"Subscribed to tokens: {self.instrument_tokens}")

    def _on_ticks(self, ws, ticks: List[Dict[str, Any]]):
        for tick in ticks:
            token = tick.get("instrument_token")
            if token:
                self.latest_ticks[token] = tick

        if self.on_ticks_callback:
            try:
                self.on_ticks_callback(ticks)
            except Exception as e:
                logger.error(f"Error in on_ticks callback: {e}")

    def _on_close(self, ws, code, reason):
        logger.warning(f"Kite WebSocket connection closed: {code} - {reason}")
        self.is_connected = False

    def _on_error(self, ws, code, reason):
        logger.error(f"Kite WebSocket error: {code} - {reason}")

    def _on_reconnect(self, ws, attempts_count):
        logger.info(f"Reconnecting WebSocket... Attempt {attempts_count}")

    def get_latest_price(self, instrument_token: int) -> Optional[float]:
        """Returns latest last traded price (LTP) for an instrument token."""
        tick = self.latest_ticks.get(instrument_token)
        return tick.get("last_price") if tick else None

    def stop(self):
        """Closes WebSocket connection gracefully."""
        if self.kws and self.is_connected:
            logger.info("Stopping KiteTicker...")
            self.kws.close()
            self.is_connected = False
