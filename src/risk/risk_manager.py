from dataclasses import dataclass
from typing import Optional, Tuple, Any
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


TRAIL_ACTIVATION_GAIN = 0.10  # start trailing once price is 10% above entry
TRAIL_BUFFER = 0.08  # stop sits 8% below the highest price seen


def compute_trailing_stop(
    entry_price: float,
    last_price: float,
    current_stop: float = 0.0,
    activation_gain: float = TRAIL_ACTIVATION_GAIN,
    trail_buffer: float = TRAIL_BUFFER,
) -> Optional[float]:
    """Returns a higher stop for a long position, or None if the stop must not move (ratchet only)."""
    if entry_price <= 0 or last_price <= entry_price * (1.0 + activation_gain):
        return None
    new_stop = round(last_price * (1.0 - trail_buffer), 2)
    return new_stop if new_stop > current_stop else None


class RiskManager:
    """Enforces mathematical position sizing, per-trade risk limits, and circuit breakers with dynamic compounding."""

    def __init__(self, risk_config: RiskConfig, sizing_mode: Optional[str] = None, *args, **kwargs):
        self.config = risk_config
        self.sizing_mode = sizing_mode or getattr(risk_config, "sizing_mode", "full_capital") or kwargs.get("sizing_mode", "full_capital")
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
        """Calculates exact quantity based on sizing mode (Full Capital Allocation vs Fixed Risk)."""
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

        # 3. Capital allocation per position slot
        slot_fraction = 1.0 / max(self.config.max_open_positions, 1)
        target_slot_capital = self.current_capital * slot_fraction

        if available_cash is not None:
            allocated_capital = min(target_slot_capital, available_cash)
        else:
            allocated_capital = target_slot_capital

        mode = getattr(self, "sizing_mode", "full_capital")
        if mode == "full_capital":
            # 100% Capital Deployment into top momentum leaders
            final_quantity = int(allocated_capital / entry_price)
        else:
            # Fixed 1-2% risk per share model
            risk_per_share = entry_price - stop_loss
            if risk_per_share <= 0:
                risk_per_share = 0.05 * entry_price

            max_risk_amount = (self.config.max_risk_per_trade_percent / 100.0) * self.current_capital
            qty_by_risk = int(max_risk_amount / risk_per_share)
            qty_by_cap = int(allocated_capital / entry_price)
            final_quantity = min(qty_by_risk, qty_by_cap)

        if final_quantity <= 0:
            return TradeCheckResult(
                is_allowed=False,
                quantity=0,
                risk_amount=0.0,
                capital_required=0.0,
                reason="Insufficient capital to buy at least 1 unit.",
            )

        capital_required = final_quantity * entry_price
        risk_per_share = (entry_price - stop_loss) if (entry_price > stop_loss > 0) else (0.05 * entry_price)
        total_risk = final_quantity * risk_per_share

        return TradeCheckResult(
            is_allowed=True,
            quantity=final_quantity,
            risk_amount=round(total_risk, 2),
            capital_required=round(capital_required, 2),
            reason="Trade approved by Risk Manager.",
        )
