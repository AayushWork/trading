import pytest
from config.config import RiskConfig
from src.risk.risk_manager import RiskManager


def test_position_sizing_within_risk_limits():
    risk_cfg = RiskConfig(
        initial_capital=100000.0,
        max_risk_per_trade_percent=1.0,  # ₹1,000 max risk
        max_capital_per_trade_percent=25.0,  # ₹25,000 max capital
        reward_risk_ratio=2.0,
    )
    rm = RiskManager(risk_cfg)

    # Entry = 1000, SL = 950 (Risk = 50 per share) -> Qty by risk = 1000 / 50 = 20 shares
    # Capital = 20 * 1000 = 20,000 (<= 25,000 cap)
    # Target = 1100 (Reward = 100, RR = 2.0)
    result = rm.calculate_position_size(
        entry_price=1000.0,
        stop_loss=950.0,
        target_price=1100.0,
        current_open_positions=0,
    )

    assert result.is_allowed is True
    assert result.quantity == 20
    assert result.risk_amount == 1000.0
    assert result.capital_required == 20000.0


def test_rejection_on_invalid_stop_loss():
    risk_cfg = RiskConfig(initial_capital=100000.0)
    rm = RiskManager(risk_cfg)

    # Stop loss higher than entry price
    result = rm.calculate_position_size(
        entry_price=1000.0,
        stop_loss=1050.0,
        target_price=1200.0,
    )
    assert result.is_allowed is False
    assert "Invalid stop loss" in result.reason


def test_circuit_breaker():
    risk_cfg = RiskConfig(initial_capital=100000.0, max_daily_loss_percent=2.0)  # Max loss ₹2,000
    rm = RiskManager(risk_cfg)

    # Loss is ₹2,500
    rm.update_pnl(realized_pnl=-2500.0)

    assert rm.circuit_breaker_triggered is True

    result = rm.calculate_position_size(
        entry_price=1000.0,
        stop_loss=950.0,
        target_price=1150.0,
    )
    assert result.is_allowed is False
    assert "Circuit breaker active" in result.reason
