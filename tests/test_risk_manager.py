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
    rm = RiskManager(risk_cfg, sizing_mode="fixed_risk")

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


def test_full_capital_allocation_mode():
    risk_cfg = RiskConfig(initial_capital=100000.0, max_open_positions=2)
    rm = RiskManager(risk_cfg, sizing_mode="full_capital")

    # ₹100,000 / 2 slots = ₹50,000 per slot
    # Price = 1000 -> 50 shares
    result = rm.calculate_position_size(
        entry_price=1000.0,
        stop_loss=900.0,
        current_open_positions=0,
    )
    assert result.is_allowed is True
    assert result.quantity == 50
    assert result.capital_required == 50000.0


def test_circuit_breaker():
    risk_cfg = RiskConfig(initial_capital=100000.0, max_daily_loss_percent=2.0)  # Max loss ₹2,000
    rm = RiskManager(risk_cfg)

    rm.update_pnl(realized_pnl=-2500.0)

    assert rm.circuit_breaker_triggered is True

    result = rm.calculate_position_size(
        entry_price=1000.0,
        stop_loss=950.0,
        target_price=1150.0,
    )
    assert result.is_allowed is False
    assert "Circuit breaker active" in result.reason
from src.risk.risk_manager import TRAIL_ACTIVATION_GAIN, TRAIL_BUFFER, compute_trailing_stop


# ------------------------------------------------------------------ trailing stop (ratchet only)
def test_trailing_stop_does_not_activate_until_ten_percent_gain():
    assert compute_trailing_stop(100.0, 100.0) is None
    assert compute_trailing_stop(100.0, 110.0) is None  # exactly +10% is not enough
    assert compute_trailing_stop(100.0, 110.01) is not None


def test_trailing_stop_sits_eight_percent_under_price():
    assert TRAIL_ACTIVATION_GAIN == 0.10 and TRAIL_BUFFER == 0.08
    assert compute_trailing_stop(100.0, 150.0) == 138.0


def test_trailing_stop_never_moves_down():
    assert compute_trailing_stop(100.0, 150.0, current_stop=138.0) is None  # same level
    assert compute_trailing_stop(100.0, 140.0, current_stop=138.0) is None  # price pulled back
    assert compute_trailing_stop(100.0, 160.0, current_stop=138.0) == 147.2


def test_trailing_stop_ignores_invalid_entry_price():
    assert compute_trailing_stop(0.0, 150.0) is None
    assert compute_trailing_stop(-5.0, 150.0) is None


# ------------------------------------------------------------------ sizing edge cases
def test_max_open_positions_blocks_new_trade():
    rm = RiskManager(RiskConfig(initial_capital=100000.0, max_open_positions=2))
    result = rm.calculate_position_size(entry_price=100.0, stop_loss=90.0, current_open_positions=2)
    assert result.is_allowed is False and "Max open positions" in result.reason


def test_available_cash_caps_the_slot_allocation():
    rm = RiskManager(RiskConfig(initial_capital=100000.0, max_open_positions=2))
    result = rm.calculate_position_size(entry_price=100.0, stop_loss=90.0, available_cash=2500.0)
    assert result.quantity == 25  # slot would be 50,000 but only 2,500 is free


def test_price_above_available_capital_is_rejected():
    rm = RiskManager(RiskConfig(initial_capital=1000.0, max_open_positions=1))
    result = rm.calculate_position_size(entry_price=5000.0, stop_loss=4500.0)
    assert result.is_allowed is False and result.quantity == 0


def test_circuit_breaker_resets_when_loss_recovers_and_counts_unrealised():
    rm = RiskManager(RiskConfig(initial_capital=100000.0, max_daily_loss_percent=2.0))
    rm.update_pnl(-1000.0, -1000.0)  # exactly the 2,000 limit
    assert rm.circuit_breaker_triggered is True
    rm.update_pnl(-1000.0, 0.0)
    assert rm.circuit_breaker_triggered is False


def test_compounding_equity_resizes_slots():
    rm = RiskManager(RiskConfig(initial_capital=100000.0, max_open_positions=2))
    rm.set_current_equity(200000.0)
    assert rm.calculate_position_size(entry_price=1000.0, stop_loss=900.0).quantity == 100
    rm.set_current_equity(-5.0)  # invalid values are ignored
    assert rm.current_capital == 200000.0


