import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from datetime import datetime, timedelta

from config.config import config, RiskConfig
from src.data.historical import HistoricalDataManager
from src.strategies.ema_momentum import EMAMomentumBreakout
from src.risk.risk_manager import RiskManager
from src.backtest.backtester import Backtester
from src.screener.screener import StockScreener, DEFAULT_UNIVERSE

# Page layout configuration
st.set_page_config(
    page_title="Algo Trading System & Multi-Decade Backtester",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.title("📈 Zerodha Algo Trading System & Research Lab")
st.markdown(
    "Test strategies across **10 to 30+ years of historical data**, scan live Nifty momentum setups, and monitor risk."
)

# ------------------------------------------------------------------------------
# Sidebar Controls
# ------------------------------------------------------------------------------
st.sidebar.header("⚙️ Strategy & Risk Settings")

selected_tab = st.sidebar.radio(
    "Navigation",
    ["📊 Multi-Decade Backtest", "🔍 Live Stock Screener", "📘 Strategy & Risk Guide"],
)

st.sidebar.markdown("---")
st.sidebar.subheader("💰 Capital & Risk Management")
initial_capital = st.sidebar.number_input(
    "Initial Capital (₹)",
    min_value=10000.0,
    max_value=10000000.0,
    value=float(config.risk.initial_capital),
    step=10000.0,
)
max_risk_pct = st.sidebar.slider(
    "Max Risk Per Trade (%)", min_value=0.5, max_value=3.0, value=1.5, step=0.25
)
max_positions = st.sidebar.slider(
    "Max Open Positions", min_value=2, max_value=10, value=4, step=1
)
max_capital_per_pos = st.sidebar.slider(
    "Max Capital Per Stock (%)", min_value=15, max_value=50, value=25, step=5
)

st.sidebar.markdown("---")
st.sidebar.subheader("📐 Strategy Parameters")
exit_mode = st.sidebar.selectbox(
    "Exit & Profit Mode",
    ["Trailing Stop (Trend Riding)", "Fixed Target (1:2 R:R)"],
    index=0,
)
fast_ema = st.sidebar.number_input("Fast EMA", value=20, min_value=5, max_value=50)
slow_ema = st.sidebar.number_input("Slow EMA", value=50, min_value=20, max_value=100)
trend_ema = st.sidebar.number_input("Major Trend EMA", value=200, min_value=100, max_value=300)
rr_ratio = st.sidebar.slider("Reward-to-Risk Ratio (if Fixed)", min_value=1.5, max_value=4.0, value=2.0, step=0.5)

# Initialize Managers
data_mgr = HistoricalDataManager()
risk_cfg = RiskConfig(
    initial_capital=initial_capital,
    max_risk_per_trade_percent=max_risk_pct,
    max_capital_per_trade_percent=float(max_capital_per_pos),
    max_open_positions=max_positions,
    reward_risk_ratio=rr_ratio,
)
risk_mgr = RiskManager(risk_cfg)

strat_exit_mode = "trailing" if "Trailing" in exit_mode else "fixed_target"
strategy = EMAMomentumBreakout(
    params={
        "fast_ema": fast_ema,
        "slow_ema": slow_ema,
        "trend_ema": trend_ema,
        "exit_mode": strat_exit_mode,
        "reward_risk_ratio": rr_ratio,
    }
)


# ------------------------------------------------------------------------------
# TAB 1: Multi-Decade Backtesting
# ------------------------------------------------------------------------------
if selected_tab == "📊 Multi-Decade Backtest":
    st.subheader("Historical Multi-Decade Simulation (2000 - Present)")

    col1, col2, col3 = st.columns([2, 1, 1])
    with col1:
        selected_symbols = st.multiselect(
            "Select Stock Universe for Backtest",
            options=DEFAULT_UNIVERSE,
            default=["RELIANCE", "TCS", "HDFCBANK", "INFY", "LT", "ICICIBANK", "SBIN", "BHARTIARTL", "TITAN", "BAJFINANCE"],
        )
    with col2:
        start_year = st.selectbox(
            "Start Year (Backtesting History)",
            options=[2000, 2005, 2010, 2015, 2018, 2020, 2022],
            index=0,  # Default to 2000 (25+ years)
        )
    with col3:
        st.write("")
        st.write("")
        run_btn = st.button("🚀 Run Backtest", type="primary")

    from_date = datetime(start_year, 1, 1)
    to_date = datetime.now()

    if run_btn and selected_symbols:
        with st.spinner(f"Downloading multi-decade historical data & simulating trades from {start_year} to {to_date.year}..."):
            data_feed = {}
            for sym in selected_symbols:
                df = data_mgr.get_multi_decade_data(sym, from_date, to_date)
                if not df.empty:
                    data_feed[sym] = df

            backtester = Backtester(
                strategy=strategy,
                risk_manager=risk_mgr,
                initial_capital=initial_capital,
            )
            results = backtester.run(data_feed)

        if results:
            st.success("✅ Backtest Simulation Completed!")

            # Metric Scorecards
            m1, m2, m3, m4, m5, m6 = st.columns(6)
            m1.metric("Final Value", f"₹{results['final_portfolio_value']:,.2f}", f"{results['total_return_pct']:+.1f}%")
            m2.metric("Annualized CAGR", f"{results['cagr_pct']:.2f}%")
            m3.metric("Max Drawdown", f"{results['max_drawdown_pct']:.2f}%", delta_color="inverse")
            m4.metric("Win Rate", f"{results['win_rate_pct']:.1f}%")
            m5.metric("Profit Factor", f"{results['profit_factor']:.2f}")
            m6.metric("Total Trades", f"{results['total_trades']}")

            # Equity Curve Chart
            eq_df = results.get("equity_df")
            if eq_df is not None and not eq_df.empty:
                st.markdown("### 📈 Portfolio Equity Growth vs Capital")
                fig_eq = go.Figure()
                fig_eq.add_trace(
                    go.Scatter(
                        x=eq_df.index,
                        y=eq_df["portfolio_value"],
                        mode="lines",
                        name="Portfolio Value (₹)",
                        line=dict(color="#00D084", width=2.5),
                        fill="tozeroy",
                        fillcolor="rgba(0, 208, 132, 0.1)",
                    )
                )
                fig_eq.add_hline(
                    y=initial_capital,
                    line_dash="dash",
                    line_color="gray",
                    annotation_text=f"Initial Capital (₹{initial_capital:,.0f})",
                )
                fig_eq.update_layout(
                    height=450,
                    margin=dict(l=20, r=20, t=30, b=20),
                    xaxis_title="Date",
                    yaxis_title="Portfolio Value (INR)",
                    template="plotly_dark",
                )
                st.plotly_chart(fig_eq)

            # Interactive Candlestick Chart for Selected Stock
            st.markdown("### 🕯️ Candlestick Chart & Signal Inspection")
            sample_sym = st.selectbox("Inspect Stock Chart with EMAs and RSI", selected_symbols)
            if sample_sym in data_feed:
                stock_df = data_feed[sample_sym].tail(300)  # Last ~1.5 years of candles
                stock_ind = strategy.calculate_indicators(stock_df)

                fig_candle = make_subplots(
                    rows=2,
                    cols=1,
                    shared_xaxes=True,
                    vertical_spacing=0.05,
                    row_heights=[0.75, 0.25],
                )

                # Candlesticks
                fig_candle.add_trace(
                    go.Candlestick(
                        x=stock_ind.index,
                        open=stock_ind["open"],
                        high=stock_ind["high"],
                        low=stock_ind["low"],
                        close=stock_ind["close"],
                        name=sample_sym,
                    ),
                    row=1,
                    col=1,
                )

                # EMAs
                fig_candle.add_trace(
                    go.Scatter(
                        x=stock_ind.index,
                        y=stock_ind[f"ema_{fast_ema}"],
                        line=dict(color="#00C4DF", width=1.5),
                        name=f"{fast_ema} EMA (Fast)",
                    ),
                    row=1,
                    col=1,
                )
                fig_candle.add_trace(
                    go.Scatter(
                        x=stock_ind.index,
                        y=stock_ind[f"ema_{slow_ema}"],
                        line=dict(color="#FFBB28", width=1.5),
                        name=f"{slow_ema} EMA (Slow)",
                    ),
                    row=1,
                    col=1,
                )
                fig_candle.add_trace(
                    go.Scatter(
                        x=stock_ind.index,
                        y=stock_ind[f"ema_{trend_ema}"],
                        line=dict(color="#FF8042", width=2),
                        name=f"{trend_ema} EMA (Trend)",
                    ),
                    row=1,
                    col=1,
                )

                # RSI Subplot
                fig_candle.add_trace(
                    go.Scatter(
                        x=stock_ind.index,
                        y=stock_ind["rsi"],
                        line=dict(color="#9254DE", width=1.5),
                        name="RSI (14)",
                    ),
                    row=2,
                    col=1,
                )
                fig_candle.add_hline(y=70, line_dash="dash", line_color="gray", row=2, col=1)
                fig_candle.add_hline(y=50, line_dash="dot", line_color="gray", row=2, col=1)
                fig_candle.add_hline(y=30, line_dash="dash", line_color="gray", row=2, col=1)

                fig_candle.update_layout(
                    height=600,
                    margin=dict(l=20, r=20, t=30, b=20),
                    xaxis_rangeslider_visible=False,
                    template="plotly_dark",
                )
                st.plotly_chart(fig_candle)

            # Trades Log
            trades = results.get("trades_list", [])
            if trades:
                st.markdown(f"### 📋 Executed Trades History ({len(trades)} Trades)")
                trade_records = [
                    {
                        "Date": t.timestamp.strftime("%Y-%m-%d"),
                        "Symbol": t.symbol,
                        "Type": t.transaction_type,
                        "Quantity": t.quantity,
                        "Exit Price (₹)": f"₹{t.price:.2f}",
                        "Realized P&L (₹)": f"₹{t.pnl:+,.2f}",
                        "Reason": t.reason,
                    }
                    for t in trades
                ]
                st.dataframe(pd.DataFrame(trade_records))


# ------------------------------------------------------------------------------
# TAB 2: Live Stock Screener
# ------------------------------------------------------------------------------
elif selected_tab == "🔍 Live Stock Screener":
    st.subheader("🔍 Nifty 50 Real-Time Setup Screener")
    st.markdown(
        "Scans Indian market leaders for **EMA Alignment, Pullbacks, and Momentum Breakouts**."
    )

    if st.button("🔄 Scan Universe Now", type="primary"):
        screener = StockScreener(data_manager=data_mgr, strategy=strategy)
        with st.spinner("Analyzing price action & indicators across universe..."):
            screener_df = screener.scan_universe(DEFAULT_UNIVERSE)

        if not screener_df.empty:
            buy_triggers = screener_df[screener_df["Status"].str.contains("BUY")]
            uptrends = screener_df[screener_df["Status"].str.contains("UPTREND")]

            col_a, col_b = st.columns(2)
            col_a.metric("Actionable BUY Signals Today", len(buy_triggers))
            col_b.metric("Stocks in Confirmed Major Uptrend", len(uptrends))

            st.markdown("### 📊 Ranked Market Setups")
            st.dataframe(
                screener_df,
                column_config={
                    "Trend Score": st.column_config.ProgressColumn(
                        "Trend Score", min_value=0, max_value=100, format="%d"
                    )
                },
            )
        else:
            st.info("No data returned for screener.")


# ------------------------------------------------------------------------------
# TAB 3: Strategy & Risk Guide
# ------------------------------------------------------------------------------
elif selected_tab == "📘 Strategy & Risk Guide":
    st.subheader("📘 Strategy Rules & Algorithmic Design")

    st.markdown(
        """
        ### 1. Why Trailing Stops Generate High CAGR vs Fixed Targets
        - **Fixed 1:2 Targets:** Cuts winners off at +4% to +6%, missing out on massive multi-month 50%–200%+ trend rallies in leaders like Reliance, TCS, Titan, and Tata Motors.
        - **Trailing Stop (Trend Riding):** Trails stop-loss behind rising prices (and exits only on 50 EMA break), letting compounding and massive multibaggers do the heavy lifting.

        ### 2. Capital Compounding & Dynamic Sizing
        - **Compounding:** As portfolio value grows (e.g. from ₹1 Lakh to ₹5 Lakhs), position sizing scales up dynamically.
        - **Risk Per Trade:** Sized dynamically between **1.0% and 1.5%** of current account equity.

        ### 3. What Does Multi-Decade Backtesting Tell Us?
        - **Regime Robustness:** Proves whether the strategy survived the 2008 Financial Crisis, 2020 Crash, and bull/bear cycles with low drawdowns.
        """
    )
