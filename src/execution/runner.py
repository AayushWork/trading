from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta
import pandas as pd

from config.config import config, RiskConfig
from src.auth.session import KiteAuthManager
from src.risk.risk_manager import RiskManager, compute_trailing_stop
from src.strategies.base import BaseStrategy, SignalType
from src.strategies.pattern_breakout import ChampionshipPatternBreakout
from src.execution.paper_broker import PaperBroker
from src.execution.order_manager import OrderManager
from src.screener.screener import StockScreener, DEFAULT_UNIVERSE
from src.execution.rotation_book import ROTATION_BOOK_PATH, load_book, save_book
from src.strategies.momentum_rotation import TOP_N, build_panels, plan_rotation, select_targets
from src.data.historical import HistoricalDataManager
from src.utils.logger import get_logger

logger = get_logger("execution.runner")

SCAN_DEPTH = 30  # names kept from a rotation scan for display
LIVE_CASH_BUFFER = 0.99  # market orders can fill above the last close; keep 1% of cash spare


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
        self.rotation_book_path = ROTATION_BOOK_PATH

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
            already_authenticated = self.kite_client is not None and self.auth_mgr.is_authenticated()
            self.kite_client = self.auth_mgr.initialize_client()
            if self.auth_mgr.is_authenticated():
                self.order_mgr.kite = self.kite_client
                if not already_authenticated:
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
                holdings_value = sum(
                    h["quantity"] * h["last_price"] for h in self.order_mgr.fetch_live_holdings().values()
                )
                return {
                    "mode": "LIVE (Zerodha Real Capital)",
                    "user_id": profile.get("user_id", "Kite User"),
                    "user_name": profile.get("user_name", "Kite Trader"),
                    "available_cash": net_cash,
                    "portfolio_value": net_cash + holdings_value,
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
        1. Ratchets upward trailing stop-losses for all active holdings and refreshes the daily-loss circuit breaker.
        2. Scans for fresh breakout signals (ranked strongest first).
        3. Executes entries until the slot limit or the circuit breaker stops them.
        """
        self.update_positions_and_stops()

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
            if order and order.get("status") in ("COMPLETE", "SUBMITTED"):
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

    # ------------------------------------------------------------------
    # Monthly 12-1 momentum rotation (see src/strategies/momentum_rotation.py)
    # ------------------------------------------------------------------
    def _rotation_state(self):
        """(rotation holdings {symbol: shares}, account cash, last-known prices of those holdings) for the active mode."""
        if self.mode == "live":
            if not (self.kite_client and self.auth_mgr.is_authenticated()):
                raise RuntimeError("Live mode requires an authenticated Kite session.")
            owned = self.order_mgr.fetch_live_holdings()
            book = load_book(self.rotation_book_path)["positions"]
            mine = {s: min(q, owned[s]["quantity"]) for s, q in book.items() if s in owned}
            cash = float(self.kite_client.margins(segment="equity").get("net", 0.0)) * LIVE_CASH_BUFFER
            prices = {s: float(owned[s]["last_price"] or owned[s]["average_price"]) for s in mine}
            return mine, cash, prices
        # Paper rotation positions are the ones opened without a trailing stop (see execute_momentum_rotation).
        mine = {s: p for s, p in self.paper_broker.positions.items() if p.position_type == "LONG" and not p.trailing_enabled}
        return (
            {s: int(p.quantity) for s, p in mine.items()},
            float(self.paper_broker.cash),
            {s: float(p.current_price) for s, p in mine.items()},
        )

    def rotation_snapshot(self) -> Dict[str, Any]:
        """Rotation holdings, spendable cash and last rebalance date for the balance panel."""
        holdings, cash, prices = self._rotation_state()
        last = load_book(self.rotation_book_path)["last_executed"] if self.mode == "live" else None
        return {
            "holdings": holdings,
            "cash": cash,
            "holdings_value": sum(q * prices.get(s, 0.0) for s, q in holdings.items()),
            "last_executed": last,
        }

    def scan_momentum_universe(self, symbols: Optional[List[str]] = None, depth: int = SCAN_DEPTH) -> Dict[str, Any]:
        """
        Ranks `symbols` (default: Nifty 500) by 12-1 momentum as of the latest completed bar. Returns the top `depth`
        names best first plus last closes for every symbol. Places no orders.
        """
        symbols = symbols or StockScreener.get_nifty_500_symbols()
        to = datetime.now()
        feed = self.data_mgr.get_multi_decade_batch(symbols, to - timedelta(days=500), to)
        feed = {s: d for s, d in feed.items() if not d.empty}
        if not feed:
            raise RuntimeError("No price data available for the rotation universe.")
        close, _, value = build_panels(feed)
        i = len(close) - 1
        return {
            "as_of": close.index[i],
            "ranked": select_targets(close, value, i, depth),
            "prices": {s: float(close[s].dropna().iloc[-1]) for s in close.columns if close[s].notna().any()},
        }

    def build_rotation_plan(self, scan: Dict[str, Any], top_n: int = TOP_N, budget: Optional[float] = None) -> Dict[str, Any]:
        """
        Sells and buys needed to hold the top `top_n` of `scan`. `budget` caps the total capital the rotation may use
        (its current holdings plus spendable cash); None uses all spendable cash. Places no orders.
        """
        holdings, cash, held_prices = self._rotation_state()
        prices = {**held_prices, **scan["prices"]}
        if budget is not None:
            held_value = sum(q * prices.get(s, 0.0) for s, q in holdings.items())
            cash = max(0.0, min(cash, budget - held_value))
        targets = list(scan["ranked"].index[:top_n])
        plan = plan_rotation(targets, holdings, prices, cash, top_n)
        plan.update(
            as_of=scan["as_of"], ranked=scan["ranked"].iloc[:top_n], holdings=holdings, prices=prices,
            cash=cash, top_n=top_n, budget=budget,
        )
        return plan

    def plan_momentum_rotation(
        self, symbols: Optional[List[str]] = None, top_n: int = TOP_N, budget: Optional[float] = None
    ) -> Dict[str, Any]:
        """Scan plus plan in one call. Run it on the last trading day of the month."""
        plan = self.build_rotation_plan(self.scan_momentum_universe(symbols), top_n, budget)
        self.log_activity(
            f"Rotation plan as of {pd.Timestamp(plan['as_of']).date()}: {len(plan['sells'])} sells, "
            f"{len(plan['buys'])} buys, {len(plan['skipped'])} skipped"
        )
        return plan

    def execute_momentum_rotation(self, plan: Dict[str, Any], confirm_live: bool = False) -> List[Dict[str, Any]]:
        """
        Executes a plan from `build_rotation_plan`, sells first. Paper: simulated fills at the plan prices.
        Live: real CNC market orders, only when `confirm_live=True`.
        """
        if self.mode == "live":
            if not confirm_live:
                raise RuntimeError("Live rotation orders need explicit confirmation (confirm_live=True).")
            return self._execute_rotation_live(plan)
        done: List[Dict[str, Any]] = []
        for sym, _qty in plan["sells"]:
            order = self.paper_broker.place_sell_order(sym, price=plan["prices"][sym], reason="Rotation exit")
            if order:
                done.append({"symbol": sym, "action": "SELL", "quantity": order.quantity, "price": order.price})
        for sym, qty, px in plan["buys"]:
            order = self.paper_broker.place_buy_order(sym, qty, px, stop_loss=0.0, trailing_enabled=False)
            if order.status == "COMPLETE":
                done.append({"symbol": sym, "action": "BUY", "quantity": order.quantity, "price": order.price})
            else:
                self.log_activity(f"Rotation buy {sym} rejected: {order.reason}", level="WARNING")
        self.log_activity(f"Rotation executed on paper: {len(done)} orders")
        return done

    def _execute_rotation_live(self, plan: Dict[str, Any]) -> List[Dict[str, Any]]:
        if not (self.kite_client and self.auth_mgr.is_authenticated()):
            raise RuntimeError("Live mode requires an authenticated Kite session.")
        positions = dict(plan["holdings"])  # reconciled with Kite, so stale book entries are dropped
        done: List[Dict[str, Any]] = []
        for sym, qty in plan["sells"]:
            self.order_mgr.cancel_live_gtts(sym)
            order = self.order_mgr.place_market_order(sym, "SELL", qty, plan["prices"][sym])
            if order:
                positions.pop(sym, None)
                done.append({"symbol": sym, "action": "SELL", "quantity": qty, "price": plan["prices"][sym], "order_id": order.get("order_id")})
            else:
                self.log_activity(f"Rotation LIVE sell {sym} failed", level="ERROR")
        for sym, qty, px in plan["buys"]:
            order = self.order_mgr.place_market_order(sym, "BUY", qty, px)
            if order:
                positions[sym] = positions.get(sym, 0) + qty
                done.append({"symbol": sym, "action": "BUY", "quantity": qty, "price": px, "order_id": order.get("order_id")})
            else:
                self.log_activity(f"Rotation LIVE buy {sym} failed", level="ERROR")
        save_book({"positions": positions, "last_executed": datetime.now().date().isoformat()}, self.rotation_book_path)
        self.log_activity(f"Rotation LIVE: {len(done)} of {len(plan['sells']) + len(plan['buys'])} orders placed")
        return done

    def refresh_circuit_breaker(self) -> None:
        """Feeds today's realized + unrealized P&L into the risk manager's daily-loss circuit breaker."""
        realized = 0.0
        unrealized = 0.0
        if self.mode == "live":
            if not self.kite_client:
                return
            try:
                for p in self.kite_client.positions().get("net", []):
                    realized += float(p.get("realised", 0.0))
                    unrealized += float(p.get("unrealised", 0.0))
            except Exception as e:
                self.log_activity(f"Could not read live P&L for circuit breaker: {e}", level="WARNING")
                return
        else:
            today = datetime.now().date()
            realized = sum(
                o.pnl - o.charges
                for o in self.paper_broker.order_history
                if o.transaction_type in ("SELL", "COVER") and o.timestamp.date() == today
            )
            unrealized = self.paper_broker.unrealized_pnl
        self.risk_mgr.update_pnl(realized, unrealized)

    def update_positions_and_stops(self) -> List[Dict[str, Any]]:
        """Updates current LTP of open positions, ratchets trailing stops, and refreshes the circuit breaker."""
        updated: List[Dict[str, Any]] = []
        if self.mode == "live":
            if not self.kite_client:
                return updated
            for sym, h in self.order_mgr.get_open_positions().items():
                ltp = h["last_price"] or h["average_price"]
                new_sl = compute_trailing_stop(h["average_price"], ltp)
                raised = bool(new_sl) and self.order_mgr.modify_live_gtt_stop_loss(sym, new_sl, ltp, h["quantity"])
                if raised:
                    self.log_activity(f"Trailing stop raised for {sym} to ₹{new_sl:.2f}")
                updated.append(
                    {
                        "symbol": sym,
                        "quantity": h["quantity"],
                        "entry_price": h["average_price"],
                        "current_price": ltp,
                        "stop_raised": raised,
                        "pnl": round((ltp - h["average_price"]) * h["quantity"], 2),
                    }
                )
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
        self.refresh_circuit_breaker()
        return updated

    def get_position_rows(self) -> List[Dict[str, Any]]:
        """Open positions normalised for display, identical shape in paper and live mode."""
        rows: List[Dict[str, Any]] = []
        if self.mode == "live":
            for sym, h in self.order_mgr.get_open_positions().items():
                ltp = h["last_price"] or h["average_price"]
                entry = h["average_price"]
                rows.append(
                    {
                        "symbol": sym,
                        "quantity": h["quantity"],
                        "entry_price": entry,
                        "current_price": ltp,
                        "stop_loss": None,  # lives on Zerodha as a GTT trigger
                        "pnl": (ltp - entry) * h["quantity"],
                        "return_pct": ((ltp - entry) / entry * 100.0) if entry else 0.0,
                    }
                )
        else:
            for p in self.paper_broker.positions.values():
                rows.append(
                    {
                        "symbol": p.symbol,
                        "quantity": p.quantity,
                        "entry_price": p.entry_price,
                        "current_price": p.current_price,
                        "stop_loss": p.stop_loss,
                        "pnl": p.unrealized_pnl,
                        "return_pct": p.return_pct,
                    }
                )
        return rows

    def emergency_square_off_all(self) -> int:
        """Closes all active open positions immediately and cancels their GTT stops. Returns positions closed."""
        closed_count = 0
        if self.mode == "live":
            if not self.kite_client:
                self.log_activity("Live square-off impossible: Kite is not authenticated.", level="ERROR")
                return 0
            try:
                holdings = self.order_mgr.fetch_live_holdings()
            except Exception as e:
                self.log_activity(f"Live square-off error: could not read holdings: {e}", level="ERROR")
                return 0
            for sym, h in holdings.items():
                self.order_mgr.cancel_live_gtts(sym)
                order = self.order_mgr._place_live_order(
                    symbol=sym,
                    transaction_type="SELL",
                    quantity=h["quantity"],
                    price=h["last_price"],
                    exchange=h["exchange"],
                    product=h["product"],
                )
                if order:
                    closed_count += 1
        else:
            for sym in list(self.paper_broker.positions.keys()):
                self.paper_broker.place_sell_order(sym, reason="Emergency Manual Square-Off")
                closed_count += 1

        self.log_activity(f"Emergency Square-Off Complete: Closed {closed_count} open positions.", level="WARNING")
        return closed_count
