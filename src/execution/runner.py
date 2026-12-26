from typing import Dict, Any, List, Optional
from datetime import datetime
import pandas as pd

from config.config import config, RiskConfig
from src.auth.session import KiteAuthManager
from src.risk.risk_manager import RiskManager
from src.strategies.base import BaseStrategy, SignalType
from src.strategies.pattern_breakout import ChampionshipPatternBreakout
from src.execution.paper_broker import PaperBroker
from src.execution.order_manager import OrderManager
from src.screener.screener import StockScreener, DEFAULT_UNIVERSE
from src.data.historical import HistoricalDataManager
from src.utils.logger import get_logger

logger = get_logger("execution.runner")


class AutonomousTradingAgent:
    """
    Autonomous Trading Agent that manages morning authentication,
    market scanning, risk-sized order execution, and trailing stop monitoring.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
        mode: str = "paper",
        initial_capital: float = 100000.0,
        max_positions: int = 3,
        strategy: Optional[BaseStrategy] = None,
    ):
        self.api_key = api_key or config.credentials.api_key
        self.api_secret = api_secret or config.credentials.api_secret
        self.mode = mode.lower()
        self.initial_capital = initial_capital
        self.max_positions = max_positions
        self.strategy = strategy or ChampionshipPatternBreakout()

        self.auth_mgr = KiteAuthManager(api_key=self.api_key, api_secret=self.api_secret)
        self.kite_client: Any = None

        self.risk_cfg = RiskConfig(
            initial_capital=initial_capital,
            max_open_positions=max_positions,
        )
        setattr(self.risk_cfg, "sizing_mode", "full_capital")
        self.risk_mgr = RiskManager(self.risk_cfg, sizing_mode="full_capital")

        self.paper_broker = PaperBroker(initial_capital=initial_capital)
        self.order_mgr = OrderManager(
            mode=self.mode,
            kite_client=None,
            risk_manager=self.risk_mgr,
            paper_broker=self.paper_broker,
            product="CNC",
        )
        self.data_mgr = HistoricalDataManager()
        self.screener = StockScreener(data_manager=self.data_mgr, strategy=self.strategy)
        self.activity_logs: List[Dict[str, Any]] = []

    def set_capital(self, amount: float, max_positions: Optional[int] = None, reset_cash: bool = False):
        """Synchronizes capital and sizing across runner, broker, and risk manager."""
        self.initial_capital = amount
        self.risk_cfg.initial_capital = amount
        self.risk_mgr.current_capital = amount
        if max_positions:
            self.max_positions = max_positions
            self.risk_cfg.max_open_positions = max_positions

        if reset_cash or (not self.paper_broker.positions and self.paper_broker.cash != amount):
            self.paper_broker.initial_capital = amount
            self.paper_broker.cash = amount

    def execute_single_signal(self, signal: Any) -> Optional[Dict[str, Any]]:
        """Executes a single candidate breakout signal."""
        self.log_activity(f"Executing Buy Order for {signal.symbol} | Entry: ₹{signal.entry_price:.2f} | SL: ₹{signal.stop_loss:.2f}")
        order = self.order_mgr.execute_signal(signal)
        if order and order.get("status") in ("COMPLETE", "SUBMITTED"):
            self.log_activity(f"Order Success: {signal.symbol} x {order.get('quantity', 0)} shares @ ₹{order.get('price', signal.entry_price):.2f}")
            return {
                "symbol": signal.symbol,
                "action": "BUY",
                "quantity": order.get("quantity", 0),
                "price": order.get("price", signal.entry_price),
                "status": order.get("status", "COMPLETE"),
                "order_id": order.get("order_id", ""),
            }
        elif order and order.get("status") == "REJECTED":
            self.log_activity(f"Order Rejected for {signal.symbol}: {order.get('reason', 'Risk/Slot limit')}", level="WARNING")
        return None

    def log_activity(self, message: str, level: str = "INFO"):
        entry = {
            "timestamp": datetime.now().strftime("%H:%M:%S"),
            "level": level,
            "message": message,
        }
        self.activity_logs.append(entry)
        logger.info(message)

    def initialize_auth(self) -> Dict[str, Any]:
        """Initializes or checks Kite Connect session."""
        if not self.auth_mgr.api_key:
            return {"authenticated": False, "reason": "Missing API Key in .env"}

        try:
            self.kite_client = self.auth_mgr.initialize_client()
            if self.auth_mgr.is_authenticated():
                self.order_mgr.kite = self.kite_client
                self.log_activity("Authenticated with Zerodha Kite Connect successfully.")
                return {"authenticated": True, "token": self.auth_mgr.access_token}
            else:
                login_url = self.auth_mgr.get_login_url()
                return {"authenticated": False, "login_url": login_url}
        except Exception as e:
            return {"authenticated": False, "error": str(e)}

    def authenticate_with_request_token(self, request_token: str) -> Dict[str, Any]:
        """Exchanges request_token for access_token and saves to cache."""
        try:
            token = self.auth_mgr.generate_session_from_request_token(request_token)
            self.kite_client = self.auth_mgr.kite
            self.order_mgr.kite = self.kite_client
            self.log_activity("Access token generated and cached for today.")
            return {"success": True, "token": token}
        except Exception as e:
            self.log_activity(f"Auth failed: {e}", level="ERROR")
            return {"success": False, "error": str(e)}

    def get_account_overview(self) -> Dict[str, Any]:
        """Returns live account balance, margins, and mode details."""
        if self.mode == "live" and self.kite_client and self.auth_mgr.is_authenticated():
            try:
                margins = self.kite_client.margins(segment="equity")
                profile = self.kite_client.profile()
                net_cash = float(margins.get("net", 0.0))
                return {
                    "mode": "LIVE (Zerodha Real Capital)",
                    "user_id": profile.get("user_id", "Kite User"),
                    "user_name": profile.get("user_name", "Kite Trader"),
                    "available_cash": net_cash,
                    "portfolio_value": net_cash,
                    "status": "Connected to Kite API",
                }
            except Exception as e:
                self.log_activity(f"Failed to fetch live Kite margins: {e}", level="WARNING")

        # Fallback to Paper Broker
        return {
            "mode": f"PAPER SIMULATION ({self.mode.upper()})",
            "user_id": "Paper Trader",
            "user_name": "Quant Algo Simulation",
            "available_cash": round(self.paper_broker.cash, 2),
            "portfolio_value": round(self.paper_broker.portfolio_value, 2),
            "status": "Active (Paper Mode)",
        }

    def scan_and_execute(self, symbols: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """
        All-in-One Autonomous Routine:
        1. Automatically ratchets upward trailing stop-losses on Zerodha Cloud for all active holdings.
        2. Checks available capital slots.
        3. Scans for fresh breakout signals and executes new entries.
        """
        # Step 1: Automatically update and ratchet GTT trailing stops on existing positions
        self.update_positions_and_stops()

        # Step 2: Scan for fresh breakout opportunities
        symbols = symbols or DEFAULT_UNIVERSE
        self.log_activity(f"Starting market scan across {len(symbols)} symbols...")

        signals = self.screener.scan_and_generate_signals(symbols)
        executed_trades = []

        if not signals:
            self.log_activity("Scan complete: No breakout triggers met entry criteria.")
            return []

        for sig in signals:
            self.log_activity(f"Found Breakout Signal: {sig.symbol} | Entry: ₹{sig.entry_price:.2f} | SL: ₹{sig.stop_loss:.2f}")
            order = self.order_mgr.execute_signal(sig)
            if order:
                executed_trades.append(
                    {
                        "symbol": sig.symbol,
                        "action": sig.signal_type.value,
                        "quantity": order.get("quantity", 0),
                        "price": order.get("price", sig.entry_price),
                        "status": order.get("status", "SUBMITTED"),
                    }
                )
                self.log_activity(f"Executed Order: {sig.symbol} x {order.get('quantity', 0)} shares @ ₹{order.get('price', sig.entry_price):.2f}")

        return executed_trades

    def update_positions_and_stops(self) -> List[Dict[str, Any]]:
        """Updates current LTP of open positions and applies trailing stops."""
        positions = self.order_mgr.get_open_positions()
        if not positions:
            return []

        updated = []
        if self.mode == "live" and self.kite_client:
            try:
                live_positions = self.kite_client.positions().get("net", [])
                for lp in live_positions:
                    qty = int(lp.get("quantity", 0))
                    if qty > 0:
                        sym = lp.get("tradingsymbol")
                        ltp = float(lp.get("last_price", lp.get("buy_price", 0.0)))
                        buy_price = float(lp.get("buy_price", ltp))
                        # Trailing stop rule: ratchet to 8% below LTP once stock gains > 10%
                        if ltp > buy_price * 1.10:
                            new_sl = round(ltp * 0.92, 2)
                            self.order_mgr.modify_live_gtt_stop_loss(sym, new_sl, ltp, qty)
                        updated.append(
                            {
                                "symbol": sym,
                                "quantity": qty,
                                "entry_price": buy_price,
                                "current_price": ltp,
                                "pnl": float(lp.get("pnl", 0.0)),
                            }
                        )
            except Exception as e:
                self.log_activity(f"Error updating live positions: {e}", level="WARNING")
        else:
            for sym, pos in list(self.paper_broker.positions.items()):
                df = self.data_mgr.get_historical_candles(sym, instrument_token=0, from_date=datetime.now() - pd.Timedelta(days=10), to_date=datetime.now())
                if not df.empty:
                    latest_close = float(df["close"].iloc[-1])
                    self.paper_broker.update_market_price(sym, latest_close)
                    updated.append(
                        {
                            "symbol": sym,
                            "quantity": pos.quantity,
                            "entry_price": pos.entry_price,
                            "current_price": latest_close,
                            "stop_loss": pos.stop_loss,
                            "pnl": round(pos.unrealized_pnl, 2),
                            "return_pct": round(pos.return_pct, 2),
                        }
                    )
        return updated

    def emergency_square_off_all(self) -> int:
        """Closes all active open positions immediately."""
        closed_count = 0
        if self.mode == "live" and self.kite_client:
            try:
                positions = self.kite_client.positions().get("net", [])
                for pos in positions:
                    qty = int(pos.get("quantity", 0))
                    if qty > 0:
                        self.kite_client.place_order(
                            variety=self.kite_client.VARIETY_REGULAR,
                            exchange=pos.get("exchange", "NSE"),
                            tradingsymbol=pos.get("tradingsymbol"),
                            transaction_type=self.kite_client.TRANSACTION_TYPE_SELL,
                            quantity=qty,
                            product=pos.get("product", "CNC"),
                            order_type=self.kite_client.ORDER_TYPE_MARKET,
                        )
                        closed_count += 1
            except Exception as e:
                self.log_activity(f"Live square-off error: {e}", level="ERROR")
        else:
            for sym in list(self.paper_broker.positions.keys()):
                self.paper_broker.place_sell_order(sym, reason="Emergency Manual Square-Off")
                closed_count += 1

        self.log_activity(f"Emergency Square-Off Complete: Closed {closed_count} open positions.", level="WARNING")
        return closed_count
