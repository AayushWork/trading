import pandas as pd
import numpy as np
from typing import Dict, List, Any, Optional
from datetime import datetime

from src.strategies.base import BaseStrategy, SignalType, TradeSignal
from src.risk.risk_manager import RiskManager
from src.execution.paper_broker import PaperBroker
from src.execution.charges_calculator import IndianMarketChargesCalculator
from src.utils.logger import get_logger

logger = get_logger("backtest")


class Backtester:
    """High-Performance Historical event-driven backtesting engine with Brokerage, Statutory Charges & Tax Deductions."""

    def __init__(
        self,
        strategy: BaseStrategy,
        risk_manager: RiskManager,
        initial_capital: float = 100000.0,
        slippage_pct: float = 0.05,
        equity_stcg_rate: float = 0.20,  # 20% STCG
        fno_tax_rate: float = 0.30,       # 30% Business / FnO Tax
    ):
        self.strategy = strategy
        self.risk_manager = risk_manager
        self.initial_capital = initial_capital
        self.slippage_pct = slippage_pct
        self.equity_stcg_rate = equity_stcg_rate
        self.fno_tax_rate = fno_tax_rate
        self.broker = PaperBroker(initial_capital=initial_capital, slippage_pct=slippage_pct)
        self.equity_curve: List[Dict[str, Any]] = []
        self.total_charges_paid = 0.0

    def run(self, data_feed: Dict[str, pd.DataFrame], start_date: Optional[datetime] = None) -> Dict[str, Any]:
        """
        Runs the event-driven backtest using vectorized signal indexing and O(1) price lookups.
        Signals fire on a bar's close and fill at the next bar's open. If `start_date` is given,
        indicators are warmed up on the earlier history in `data_feed` but trading starts on `start_date`.
        """
        self.equity_curve = []
        self.total_charges_paid = 0.0

        # Precompute vectorized signals & fast O(1) price lookup tables
        signals_by_date: Dict[Any, List[TradeSignal]] = {}
        close_prices: Dict[str, Dict[Any, float]] = {}
        open_prices: Dict[str, Dict[Any, float]] = {}
        all_timestamps_set = set()

        for s, df in data_feed.items():
            if len(df) < 30:
                continue

            # Fast O(1) price dictionaries (signals fill at the NEXT bar's open)
            close_dict = dict(zip(df.index, df["close"].astype(float)))
            close_prices[s] = close_dict
            open_col = df["open"] if "open" in df.columns else df["close"]
            open_prices[s] = dict(zip(df.index, open_col.astype(float)))
            all_timestamps_set.update(df.index)

            # Vectorized signals
            sym_signals = self.strategy.generate_signals_vectorized(df, s)
            for ts, sig in sym_signals.items():
                if ts not in signals_by_date:
                    signals_by_date[ts] = []
                signals_by_date[ts].append(sig)

        all_timestamps = sorted(list(all_timestamps_set))
        if start_date is not None:
            start_ts = pd.Timestamp(start_date)
            all_timestamps = [t for t in all_timestamps if t >= start_ts]
        if not all_timestamps:
            return {}

        is_fno = "FnO" in self.strategy.name or any(s.startswith("^") for s in close_prices.keys())
        is_options = "Option" in self.strategy.name
        leverage = 3.0 if is_fno else 1.0

        self.broker.is_fno = is_fno
        self.broker.is_options = is_options

        pending: List[Any] = []  # signals generated on the previous bar, filled at this bar's open

        for current_time in all_timestamps:
            # 1. Update compounding equity
            self.risk_manager.set_current_equity(self.broker.portfolio_value)

            # 2. Fill the previous bar's signals at this bar's open (no look-ahead)
            carried: List[Any] = []
            for signal in pending:
                symbol = signal.symbol
                fill_open = open_prices.get(symbol, {}).get(current_time)
                if fill_open is None:
                    carried.append(signal)  # no bar for this symbol today; retry next bar
                    continue
                self._execute_signal(signal, fill_open, current_time, is_fno, leverage)
            pending = carried

            # 3. Update price and trailing stop ONLY for active open positions (at the close)
            for symbol, pos in list(self.broker.positions.items()):
                sym_prices = close_prices.get(symbol)
                if sym_prices and current_time in sym_prices:
                    self.broker.update_market_price(symbol, sym_prices[current_time], timestamp=current_time)

            # Record daily equity point
            self.equity_curve.append(
                {
                    "date": current_time,
                    "portfolio_value": self.broker.portfolio_value,
                    "cash": self.broker.cash,
                    "open_positions": len(self.broker.positions),
                }
            )

            # 4. Signals fired on this bar's close become orders for the next bar's open
            pending.extend(signals_by_date.get(current_time, []))

        # Liquidate open positions at final close price for complete accounting
        if all_timestamps:
            final_time = all_timestamps[-1]
            for symbol in list(self.broker.positions.keys()):
                sym_prices = close_prices.get(symbol)
                if sym_prices and final_time in sym_prices:
                    final_close = sym_prices[final_time]
                    self.broker.place_sell_order(symbol, price=final_close, reason="Backtest End Liquidation", timestamp=final_time)

        self.total_charges_paid = self.broker.total_charges_paid

        return self._generate_report(all_timestamps, is_fno=is_fno)

    def _execute_signal(self, signal, fill_open: float, current_time, is_fno: bool, leverage: float) -> None:
        """Executes a signal generated on the previous bar at this bar's open price."""
        symbol = signal.symbol

        if signal.signal_type == SignalType.BUY:
            if symbol in self.broker.positions and self.broker.positions[symbol].position_type == "SHORT":
                self.broker.place_sell_order(symbol, price=fill_open, reason="Reverse to Long", timestamp=current_time)

            # Gapped through the stop: the setup is invalid, skip it
            if symbol not in self.broker.positions and not (signal.stop_loss > 0 and fill_open <= signal.stop_loss):
                check = self.risk_manager.calculate_position_size(
                    entry_price=fill_open,
                    stop_loss=signal.stop_loss,
                    target_price=signal.target_price,
                    current_open_positions=len(self.broker.positions),
                    available_cash=self.broker.cash,
                )
                if check.is_allowed and check.quantity > 0:
                    self.broker.place_buy_order(
                        symbol=symbol,
                        quantity=check.quantity,
                        price=fill_open,
                        stop_loss=signal.stop_loss,
                        target_price=signal.target_price,
                        leverage=leverage,
                        timestamp=current_time,
                    )

        elif signal.signal_type == SignalType.SELL:
            if symbol in self.broker.positions and self.broker.positions[symbol].position_type == "LONG":
                self.broker.place_sell_order(symbol, price=fill_open, reason=signal.reason, timestamp=current_time)

            if is_fno and symbol not in self.broker.positions and not (signal.stop_loss > 0 and fill_open >= signal.stop_loss):
                check = self.risk_manager.calculate_position_size(
                    entry_price=fill_open,
                    stop_loss=signal.stop_loss,
                    target_price=signal.target_price,
                    current_open_positions=len(self.broker.positions),
                    available_cash=self.broker.cash,
                )
                if check.is_allowed and check.quantity > 0:
                    self.broker.place_short_order(
                        symbol=symbol,
                        quantity=check.quantity,
                        price=fill_open,
                        stop_loss=signal.stop_loss,
                        target_price=signal.target_price,
                        leverage=leverage,
                        timestamp=current_time,
                    )

    def _generate_report(self, all_timestamps: List[datetime], is_fno: bool = False) -> Dict[str, Any]:
        """Calculates performance analytics net of charges and capital gains tax."""
        trades = [o for o in self.broker.order_history if o.transaction_type in ("SELL", "COVER")]
        total_trades = len(trades)
        # Trade results are net of brokerage & statutory charges
        winning_trades = [t for t in trades if t.pnl - t.charges > 0]
        losing_trades = [t for t in trades if t.pnl - t.charges <= 0]

        win_count = len(winning_trades)
        loss_count = len(losing_trades)
        win_rate = (win_count / total_trades * 100.0) if total_trades > 0 else 0.0

        gross_profit = sum(t.pnl - t.charges for t in winning_trades)
        gross_loss = abs(sum(t.pnl - t.charges for t in losing_trades))
        profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else (gross_profit if gross_profit > 0 else 1.0)

        # Portfolio values
        final_portfolio_value = self.broker.portfolio_value
        net_profit_before_tax = final_portfolio_value - self.initial_capital

        # Tax: equity uses per-FY STCG/LTCG on realized trades; FnO is flat business-income tax
        if is_fno:
            tax_paid = IndianMarketChargesCalculator.calculate_tax(
                net_profit_before_tax=net_profit_before_tax,
                is_fno=True,
                fno_income_tax_rate=self.fno_tax_rate,
            )
        else:
            tax_paid = IndianMarketChargesCalculator.calculate_equity_tax(
                [(t.timestamp, t.holding_days, t.pnl - t.charges) for t in trades],
                stcg_rate=self.equity_stcg_rate,
            )

        net_portfolio_value_after_tax = final_portfolio_value - tax_paid
        net_profit_after_tax = net_portfolio_value_after_tax - self.initial_capital
        total_net_return_pct = (net_profit_after_tax / self.initial_capital) * 100.0

        eq_df = pd.DataFrame(self.equity_curve)
        gross_cagr_pct = 0.0
        net_cagr_pct = 0.0
        max_drawdown_pct = 0.0
        sharpe_ratio = 0.0

        if not eq_df.empty:
            eq_df.set_index("date", inplace=True)
            start_dt = eq_df.index[0]
            end_dt = eq_df.index[-1]
            years = max((end_dt - start_dt).days / 365.25, 0.1)
            gross_val_pre_charges = final_portfolio_value + self.total_charges_paid

            if gross_val_pre_charges > 0:
                gross_cagr_pct = (((gross_val_pre_charges / self.initial_capital) ** (1.0 / years)) - 1.0) * 100.0

            if net_portfolio_value_after_tax > 0:
                net_cagr_pct = (((net_portfolio_value_after_tax / self.initial_capital) ** (1.0 / years)) - 1.0) * 100.0

            rolling_max = eq_df["portfolio_value"].cummax()
            drawdowns = (eq_df["portfolio_value"] - rolling_max) / rolling_max * 100.0
            max_drawdown_pct = abs(float(drawdowns.min())) if not drawdowns.empty else 0.0

            daily_returns = eq_df["portfolio_value"].pct_change().dropna()
            if len(daily_returns) > 1 and daily_returns.std() > 0:
                rf_daily = (1 + 0.06) ** (1 / 252) - 1
                excess_returns = daily_returns - rf_daily
                sharpe_ratio = float((excess_returns.mean() / daily_returns.std()) * np.sqrt(252))

        return {
            "initial_capital": self.initial_capital,
            "gross_portfolio_value_pre_charges": round(final_portfolio_value + self.total_charges_paid, 2),
            "final_portfolio_value": round(final_portfolio_value, 2),
            "total_charges_paid": round(self.total_charges_paid, 2),
            "tax_paid": round(tax_paid, 2),
            "net_final_value_after_tax": round(net_portfolio_value_after_tax, 2),
            "net_profit_after_tax": round(net_profit_after_tax, 2),
            "total_return_pct": round(((final_portfolio_value - self.initial_capital) / self.initial_capital) * 100.0, 2),
            "total_net_return_pct": round(total_net_return_pct, 2),
            "gross_cagr_pct": round(gross_cagr_pct, 2),
            "cagr_pct": round(net_cagr_pct, 2),  # Default CAGR reported as NET after tax & charges
            "max_drawdown_pct": round(max_drawdown_pct, 2),
            "sharpe_ratio": round(sharpe_ratio, 2),
            "total_trades": total_trades,
            "win_count": win_count,
            "loss_count": loss_count,
            "win_rate_pct": round(win_rate, 2),
            "gross_profit": round(gross_profit, 2),
            "gross_loss": round(gross_loss, 2),
            "profit_factor": round(profit_factor, 2),
            "open_positions": len(self.broker.positions),
            "equity_df": eq_df,
            "equity_curve": self.equity_curve,
            "trades_list": trades,
        }
