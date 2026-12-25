from dataclasses import dataclass
from typing import Optional, Tuple
from config.config import RiskConfig
from src.utils.logger import get_logger

logger = get_logger("risk")


@dataclass
class TradeCheckResult:
    is_allowed: bool
    quantity: int
    risk_amount: float
    capital_required: float
    reason: str = ""


class RiskManager:
    """Enforces mathematical position sizing, per-trade risk limits, and circuit breakers with dynamic compounding."""

    def __init__(self, risk_config: RiskConfig):
        self.config = risk_config
        self.current_capital = self.config.initial_capital
        self.daily_realized_pnl = 0.0
        self.daily_unrealized_pnl = 0.0
        self.circuit_breaker_triggered = False

    def set_current_equity(self, portfolio_value: float):
        """Updates equity for compounding position sizing."""
        if portfolio_value > 0:
            self.current_capital = portfolio_value

    def update_pnl(self, realized_pnl: float, unrealized_pnl: float = 0.0):
        """Updates current daily PnL and checks circuit breaker."""
        self.daily_realized_pnl = realized_pnl
        self.daily_unrealized_pnl = unrealized_pnl
        total_pnl = self.daily_realized_pnl + self.daily_unrealized_pnl

        # Max daily drawdown threshold in currency (e.g. 2% of equity)
        max_daily_loss = (self.config.max_daily_loss_percent / 100.0) * self.current_capital

        if total_pnl <= -max_daily_loss:
            if not self.circuit_breaker_triggered:
                logger.error(
                    f"CIRCUIT BREAKER TRIGGERED: Daily loss (₹{abs(total_pnl):.2f}) reached max limit (₹{max_daily_loss:.2f})!"
                )
            self.circuit_breaker_triggered = True
        else:
            self.circuit_breaker_triggered = False

    def calculate_position_size(
        self,
        entry_price: float,
        stop_loss: float,
        target_price: Optional[float] = None,
        current_open_positions: int = 0,
        available_cash: Optional[float] = None,
    ) -> TradeCheckResult:
        """Validates trade feasibility and calculates exact quantity using strict risk-to-reward."""
        # 1. Circuit breaker check
        if self.circuit_breaker_triggered:
            return TradeCheckResult(
                is_allowed=False,
                quantity=0,
                risk_amount=0.0,
                capital_required=0.0,
                reason="Circuit breaker active: Daily loss limit reached.",
            )

        # 2. Open positions limit check
        if current_open_positions >= self.config.max_open_positions:
            return TradeCheckResult(
                is_allowed=False,
                quantity=0,
                risk_amount=0.0,
                capital_required=0.0,
                reason=f"Max open positions ({self.config.max_open_positions}) reached.",
            )

        # 3. Valid stop loss check
        risk_per_share = entry_price - stop_loss
        if risk_per_share <= 0:
            return TradeCheckResult(
                is_allowed=False,
                quantity=0,
                risk_amount=0.0,
                capital_required=0.0,
                reason=f"Invalid stop loss: Entry ({entry_price}) must be higher than SL ({stop_loss}).",
            )

        # 4. Reward to Risk check (only if fixed target is supplied)
        if target_price is not None and target_price > 0:
            reward_per_share = target_price - entry_price
            if reward_per_share > 0:
                rr_ratio = reward_per_share / risk_per_share
                if round(rr_ratio, 2) < round(self.config.reward_risk_ratio, 2):
                    return TradeCheckResult(
                        is_allowed=False,
                        quantity=0,
                        risk_amount=0.0,
                        capital_required=0.0,
                        reason=f"Reward:Risk ratio ({rr_ratio:.2f}) is below minimum requirement ({self.config.reward_risk_ratio}:1).",
                    )

        # 5. Quantity calculation based on maximum risk % per trade
        max_risk_amount = (self.config.max_risk_per_trade_percent / 100.0) * self.current_capital
        qty_by_risk = int(max_risk_amount / risk_per_share)

        # 6. Maximum capital cap per position (divide available capital evenly across max open positions)
        effective_cap_pct = max(self.config.max_capital_per_trade_percent, 100.0 / max(self.config.max_open_positions, 1))
        max_capital_allocation = (effective_cap_pct / 100.0) * self.current_capital
        if available_cash is not None:
            max_capital_allocation = min(max_capital_allocation, available_cash)

        qty_by_capital = int(max_capital_allocation / entry_price)

        final_quantity = min(qty_by_risk, qty_by_capital)

        if final_quantity <= 0:
            return TradeCheckResult(
                is_allowed=False,
                quantity=0,
                risk_amount=0.0,
                capital_required=0.0,
                reason="Calculated quantity is 0 (price or risk parameters too high for available capital).",
            )

        capital_required = final_quantity * entry_price
        total_risk = final_quantity * risk_per_share

        return TradeCheckResult(
            is_allowed=True,
            quantity=final_quantity,
            risk_amount=round(total_risk, 2),
            capital_required=round(capital_required, 2),
            reason="Trade approved by Risk Manager.",
        )
