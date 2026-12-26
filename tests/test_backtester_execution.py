from datetime import datetime

import pandas as pd
import pytest

from config.config import RiskConfig
from src.backtest.backtester import Backtester
from src.risk.risk_manager import RiskManager
from src.strategies.base import BaseStrategy, SignalType, TradeSignal


class ScriptedStrategy(BaseStrategy):
    """Emits exactly the signals it is given, keyed by the bar on whose close they fire."""

    def __init__(self, script):
        super().__init__(name="Scripted")
        self.script = script  # {timestamp: (SignalType, stop_loss)}

    def calculate_indicators(self, df):
        return df

    def generate_signal(self, df, symbol):
        return None

    def generate_signals_vectorized(self, df, symbol):
        out = {}
        for ts, (kind, stop) in self.script.items():
            if ts in df.index:
                out[ts] = TradeSignal(symbol, kind, float(df.loc[ts, "close"]), stop, 0.0, ts, reason="scripted")
        return out


def bars(n=60, start="2024-01-01", close=100.0, open_offset=0.0):
    idx = pd.bdate_range(start, periods=n)
    df = pd.DataFrame(
        {"open": close + open_offset, "high": close + 1, "low": close - 1, "close": close, "volume": 1000.0}, index=idx
    )
    df.index.name = "date"
    return df


def make_bt(strategy, capital=100000.0, max_positions=1):
    rm = RiskManager(RiskConfig(initial_capital=capital, max_open_positions=max_positions))
    return Backtester(strategy, rm, initial_capital=capital, slippage_pct=0.0)


def test_signal_fills_at_next_bar_open_not_signal_close():
    df = bars()
    df["open"] = df["close"] + 5.0  # every open is 5 above its close, so close/open fills are distinguishable
    t_sig, t_next = df.index[40], df.index[41]
    bt = make_bt(ScriptedStrategy({t_sig: (SignalType.BUY, 50.0)}))
    bt.run({"X": df})
    buy = [o for o in bt.broker.order_history if o.transaction_type == "BUY"][0]
    assert buy.timestamp == t_next
    assert buy.price == pytest.approx(float(df.loc[t_next, "open"]))
    assert buy.price != pytest.approx(float(df.loc[t_sig, "close"]))


def test_signal_on_last_bar_is_never_executed():
    df = bars()
    bt = make_bt(ScriptedStrategy({df.index[-1]: (SignalType.BUY, 50.0)}))
    report = bt.run({"X": df})
    assert report["total_trades"] == 0
    assert not bt.broker.order_history


def test_gap_down_through_stop_skips_the_entry():
    df = bars()
    t_sig, t_next = df.index[40], df.index[41]
    df.loc[t_next:, ["open", "high", "low", "close"]] = 80.0  # opens below the 90 stop
    bt = make_bt(ScriptedStrategy({t_sig: (SignalType.BUY, 90.0)}))
    bt.run({"X": df})
    assert not [o for o in bt.broker.order_history if o.transaction_type == "BUY"]


def test_sell_signal_exits_at_next_open_and_reports_net_pnl():
    df = bars()
    df.loc[df.index[45]:, ["open", "high", "low", "close"]] = 110.0
    buy_ts, sell_ts = df.index[40], df.index[44]
    bt = make_bt(ScriptedStrategy({buy_ts: (SignalType.BUY, 50.0), sell_ts: (SignalType.SELL, 0.0)}))
    report = bt.run({"X": df})
    sells = [o for o in bt.broker.order_history if o.transaction_type == "SELL"]
    assert len(sells) == 1 and sells[0].timestamp == df.index[45]
    assert sells[0].price == pytest.approx(110.0)
    assert report["total_trades"] == 1 and report["win_count"] == 1
    assert report["total_charges_paid"] > 0


def test_win_rate_is_net_of_charges():
    """A trade with a tiny gross gain that charges wipe out must count as a loss."""
    df = bars()
    df.loc[df.index[45]:, ["open", "high", "low", "close"]] = 100.05
    bt = make_bt(ScriptedStrategy({df.index[40]: (SignalType.BUY, 50.0), df.index[44]: (SignalType.SELL, 0.0)}))
    report = bt.run({"X": df})
    trade = report["trades_list"][0]
    assert trade.pnl > 0 and trade.pnl - trade.charges < 0
    assert report["win_count"] == 0 and report["loss_count"] == 1
    assert report["win_rate_pct"] == 0.0


def test_open_position_is_liquidated_at_end_and_accounting_balances():
    df = bars()
    df.loc[df.index[50]:, ["open", "high", "low", "close"]] = 120.0
    bt = make_bt(ScriptedStrategy({df.index[40]: (SignalType.BUY, 50.0)}))
    report = bt.run({"X": df})
    assert report["open_positions"] == 0
    assert report["total_trades"] == 1
    assert report["gross_portfolio_value_pre_charges"] - report["total_charges_paid"] == pytest.approx(
        report["final_portfolio_value"], abs=0.02
    )
    assert report["final_portfolio_value"] - report["tax_paid"] == pytest.approx(report["net_final_value_after_tax"], abs=0.02)


def test_equity_tax_is_zero_on_a_loss_and_positive_on_a_gain():
    loss = bars()
    loss.loc[loss.index[45]:, ["open", "high", "low", "close"]] = 95.0
    bt = make_bt(ScriptedStrategy({loss.index[40]: (SignalType.BUY, 50.0), loss.index[44]: (SignalType.SELL, 0.0)}))
    assert bt.run({"X": loss})["tax_paid"] == 0.0

    gain = bars()
    gain.loc[gain.index[45]:, ["open", "high", "low", "close"]] = 130.0
    bt = make_bt(ScriptedStrategy({gain.index[40]: (SignalType.BUY, 50.0), gain.index[44]: (SignalType.SELL, 0.0)}))
    report = bt.run({"X": gain})
    assert report["tax_paid"] > 0
    net_trade_gain = sum(t.pnl - t.charges for t in report["trades_list"])
    assert report["tax_paid"] == pytest.approx(0.20 * net_trade_gain, rel=0.01)  # short-term: 20%


def test_stop_loss_exit_inside_backtest():
    df = bars()
    df.loc[df.index[45]:, ["open", "high", "low", "close"]] = 85.0  # falls through the 90 stop
    bt = make_bt(ScriptedStrategy({df.index[40]: (SignalType.BUY, 90.0)}))
    report = bt.run({"X": df})
    sells = [o for o in bt.broker.order_history if o.transaction_type == "SELL"]
    assert sells[0].reason == "Trailing SL Hit"
    assert report["win_count"] == 0


def test_start_date_trades_only_from_start_but_uses_earlier_history_for_signals():
    df = bars(n=120)
    early, late = df.index[40], df.index[100]
    start = df.index[60]
    bt = make_bt(ScriptedStrategy({early: (SignalType.BUY, 50.0), late: (SignalType.BUY, 50.0)}))
    report = bt.run({"X": df}, start_date=start.to_pydatetime())
    buys = [o for o in bt.broker.order_history if o.transaction_type == "BUY"]
    assert [b.timestamp for b in buys] == [df.index[101]]  # the early signal predates start_date
    assert report["equity_df"].index.min() >= start


def test_slot_limit_is_enforced_across_symbols():
    a, b = bars(), bars()
    script = {a.index[40]: (SignalType.BUY, 50.0)}
    bt = make_bt(ScriptedStrategy(script), max_positions=1)
    bt.run({"A": a, "B": b})
    assert len([o for o in bt.broker.order_history if o.transaction_type == "BUY"]) == 1


def test_empty_or_short_feed_returns_empty_report():
    bt = make_bt(ScriptedStrategy({}))
    assert bt.run({}) == {}
    assert bt.run({"X": bars(n=10)}) == {}
