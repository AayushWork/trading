import pandas as pd
import numpy as np
from typing import Dict, List, Any, Optional
from datetime import datetime

from src.strategies.base import BaseStrategy, SignalType
from src.risk.risk_manager import RiskManager
from src.execution.paper_broker import PaperBroker
from src.utils.logger import get_logger

logger = get_logger("backtest")


class Backtester:
    """High-Performance Historical event-driven backtesting engine with Long/Short and FnO Futures leverage support."""

    def __init__(
        self,
        strategy: BaseStrategy,
        risk_manager: RiskManager,
        initial_capital: float = 100000.0,
        slippage_pct: float = 0.05,
    ):
        self.strategy = strategy
        self.risk_manager = risk_manager
        self.initial_capital = initial_capital
        self.slippage_pct = slippage_pct
        self.broker = PaperBroker(initial_capital=initial_capital, slippage_pct=slippage_pct)
        self.equity_curve: List[Dict[str, Any]] = []

    def run(self, data_feed: Dict[str, pd.DataFrame]) -> Dict[str, Any]:
        """Runs fast event-driven backtest with precomputed indicator caching."""
        self.equity_curve = []
        
        # Precompute indicators once for all instruments
        precomputed = {}
        for s, df in data_feed.items():
            if len(df) >= 30:
                precomputed[s] = self.strategy.calculate_indicators(df)

        all_timestamps = sorted(
            list(set(ts for df in precomputed.values() for ts in df.index if not pd.isna(ts)))
        )

        if not all_timestamps:
            return {}

        is_fno = "FnO" in self.strategy.name or any(s.startswith("^") for s in precomputed.keys())
        leverage = 3.0 if is_fno else 1.0

        for current_time in all_timestamps:
            # 1. Update compounding equity
            self.risk_manager.set_current_equity(self.broker.portfolio_value)

            # 2. Update price and trailing stop
            for symbol, pos in list(self.broker.positions.items()):
                if symbol in precomputed and current_time in precomputed[symbol].index:
                    close_price = float(precomputed[symbol].loc[current_time, "close"])
                    self.broker.update_market_price(symbol, close_price, timestamp=current_time)

            # 3. Evaluate strategy signals using precomputed indicators
            for symbol, df_ind in precomputed.items():
                if current_time not in df_ind.index:
                    continue

                idx_loc = df_ind.index.get_loc(current_time)
                if isinstance(idx_loc, slice):
                    idx_loc = idx_loc.stop - 1

                if idx_loc < 30:
                    continue

                # Pass just the last 2 rows (latest and prev) since indicators are already precalculated
                historical_slice = df_ind.iloc[idx_loc - 1 : idx_loc + 1]
                signal = self.strategy.generate_signal(historical_slice, symbol)
                if not signal:
                    continue

                current_price = float(df_ind.loc[current_time, "close"])

                # Handle BUY / LONG Signal
                if signal.signal_type == SignalType.BUY:
                    if symbol in self.broker.positions and self.broker.positions[symbol].position_type == "SHORT":
                        self.broker.place_sell_order(symbol, price=current_price, reason="Reverse to Long", timestamp=current_time)

                    if symbol not in self.broker.positions:
                        open_pos_count = len(self.broker.positions)
                        check = self.risk_manager.calculate_position_size(
                            entry_price=signal.entry_price,
                            stop_loss=signal.stop_loss,
                            target_price=signal.target_price,
                            current_open_positions=open_pos_count,
                            available_cash=self.broker.cash,
                        )
                        if check.is_allowed and check.quantity > 0:
                            self.broker.place_buy_order(
                                symbol=symbol,
                                quantity=check.quantity,
                                price=signal.entry_price,
                                stop_loss=signal.stop_loss,
                                target_price=signal.target_price,
                                leverage=leverage,
                                timestamp=current_time,
                            )

                # Handle SELL / SHORT Signal
                elif signal.signal_type == SignalType.SELL:
                    if symbol in self.broker.positions and self.broker.positions[symbol].position_type == "LONG":
                        self.broker.place_sell_order(symbol, price=current_price, reason=signal.reason, timestamp=current_time)

                    if is_fno and symbol not in self.broker.positions:
                        open_pos_count = len(self.broker.positions)
                        check = self.risk_manager.calculate_position_size(
                            entry_price=signal.entry_price,
                            stop_loss=signal.stop_loss,
                            target_price=signal.target_price,
                            current_open_positions=open_pos_count,
                            available_cash=self.broker.cash,
                        )
                        if check.is_allowed and check.quantity > 0:
                            self.broker.place_short_order(
                                symbol=symbol,
                                quantity=check.quantity,
                                price=signal.entry_price,
                                stop_loss=signal.stop_loss,
                                target_price=signal.target_price,
                                leverage=leverage,
                                timestamp=current_time,
                            )

            # Record daily equity
            self.equity_curve.append(
                {
                    "date": current_time,
                    "portfolio_value": self.broker.portfolio_value,
                    "cash": self.broker.cash,
                    "open_positions": len(self.broker.positions),
                }
            )

        return self._generate_report(all_timestamps)

    def _generate_report(self, all_timestamps: List[datetime]) -> Dict[str, Any]:
        """Calculates performance analytics from the trade log."""
        trades = [o for o in self.broker.order_history if o.transaction_type in ("SELL", "COVER")]
        total_trades = len(trades)
        winning_trades = [t for t in trades if t.pnl > 0]
        losing_trades = [t for t in trades if t.pnl <= 0]

        win_count = len(winning_trades)
        loss_count = len(losing_trades)
        win_rate = (win_count / total_trades * 100.0) if total_trades > 0 else 0.0

        gross_profit = sum(t.pnl for t in winning_trades)
        gross_loss = abs(sum(t.pnl for t in losing_trades))
        net_profit = self.broker.total_realized_pnl + self.broker.unrealized_pnl
        profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else (gross_profit if gross_profit > 0 else 1.0)

        final_portfolio_value = self.broker.portfolio_value
        total_return_pct = ((final_portfolio_value - self.initial_capital) / self.initial_capital) * 100.0

        eq_df = pd.DataFrame(self.equity_curve)
        cagr_pct = 0.0
        max_drawdown_pct = 0.0
        sharpe_ratio = 0.0

        if not eq_df.empty:
            eq_df.set_index("date", inplace=True)
            start_dt = eq_df.index[0]
            end_dt = eq_df.index[-1]
            years = max((end_dt - start_dt).days / 365.25, 0.1)

            if final_portfolio_value > 0:
                cagr_pct = (((final_portfolio_value / self.initial_capital) ** (1.0 / years)) - 1.0) * 100.0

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
            "final_portfolio_value": round(final_portfolio_value, 2),
            "net_profit": round(net_profit, 2),
            "total_return_pct": round(total_return_pct, 2),
            "cagr_pct": round(cagr_pct, 2),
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
            "trades_list": trades,
        }
