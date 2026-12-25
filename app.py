import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from datetime import datetime, timedelta

from config.config import config, RiskConfig
from src.data.historical import HistoricalDataManager
from src.strategies.ema_momentum import EMAMomentumBreakout
from src.strategies.fno_momentum import FnODirectionalMomentum
from src.strategies.relative_strength import RelativeStrengthMomentum
from src.risk.risk_manager import RiskManager
from src.backtest.backtester import Backtester
from src.screener.screener import StockScreener, DEFAULT_UNIVERSE

# Extended Universe with Nifty Index Tickers
FULL_UNIVERSE = ["^NSEI", "^NSEBANK"] + DEFAULT_UNIVERSE

# Page layout configuration
st.set_page_config(
    page_title="Algo Trading System & Multi-Decade Backtester",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.title("📈 Zerodha Algo Trading System & Research Lab")
st.markdown(
    "Backtest high-alpha strategies across **10 to 30+ years**, scan real-time Nifty leaders, and compare FnO vs Stock Momentum."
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
st.sidebar.subheader("🎯 Strategy Selector")
selected_strat_name = st.sidebar.selectbox(
    "Choose Strategy Engine",
    [
        "🚀 High-Alpha Relative Strength (Target 30-40%+ CAGR)",
        "⚡ Nifty/BankNifty 2-Way FnO Trend (Long & Short)",
        "🛡️ Conservative Swing Breakout (Low Drawdown)",
    ],
    index=0,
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
    "Max Risk Per Trade (%)", min_value=1.0, max_value=5.0, value=2.5, step=0.5
)
max_positions = st.sidebar.slider(
    "Max Open Positions", min_value=1, max_value=8, value=3, step=1
)
max_capital_per_pos = st.sidebar.slider(
    "Max Capital Per Stock (%)", min_value=20, max_value=100, value=35, step=5
)

# Initialize Strategy
if "High-Alpha" in selected_strat_name:
    strategy = RelativeStrengthMomentum()
    default_symbols = ["RELIANCE", "TCS", "HDFCBANK", "INFY", "TITAN", "BAJFINANCE", "TATAMOTORS", "LT", "SBIN", "ICICIBANK"]
elif "FnO" in selected_strat_name:
    strategy = FnODirectionalMomentum()
    default_symbols = ["^NSEI", "^NSEBANK"]
else:
    strategy = EMAMomentumBreakout(params={"exit_mode": "trailing"})
    default_symbols = ["RELIANCE", "TCS", "HDFCBANK", "INFY", "LT", "ICICIBANK"]

# Initialize Managers
data_mgr = HistoricalDataManager()
risk_cfg = RiskConfig(
    initial_capital=initial_capital,
    max_risk_per_trade_percent=max_risk_pct,
    max_capital_per_trade_percent=float(max_capital_per_pos),
    max_open_positions=max_positions,
)
risk_mgr = RiskManager(risk_cfg)


# ------------------------------------------------------------------------------
# TAB 1: Multi-Decade Backtesting
# ------------------------------------------------------------------------------
if selected_tab == "📊 Multi-Decade Backtest":
    st.subheader(f"Historical Multi-Decade Simulation: {strategy.name}")

    col1, col2, col3 = st.columns([2, 1, 1])
    with col1:
        selected_symbols = st.multiselect(
            "Select Tickers for Backtest",
            options=FULL_UNIVERSE,
            default=default_symbols,
        )
    with col2:
        start_year = st.selectbox(
            "Start Year (Backtesting History)",
            options=[2000, 2005, 2008, 2010, 2015, 2020],
            index=1,  # Default to 2005 (20+ years)
        )
    with col3:
        st.write("")
        st.write("")
        run_btn = st.button("🚀 Run Backtest", type="primary")

    from_date = datetime(start_year, 1, 1)
    to_date = datetime.now()

    if run_btn and selected_symbols:
        with st.spinner(f"Simulating {strategy.name} across multi-decade history ({start_year} - {to_date.year})..."):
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
            st.markdown("### 🕯️ Candlestick Chart & Technical Indicators")
            sample_sym = st.selectbox("Inspect Ticker Chart", selected_symbols)
            if sample_sym in data_feed:
                stock_df = data_feed[sample_sym].tail(300)
                stock_ind = strategy.calculate_indicators(stock_df)

                fig_candle = make_subplots(
                    rows=2,
                    cols=1,
                    shared_xaxes=True,
                    vertical_spacing=0.05,
                    row_heights=[0.75, 0.25],
                )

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

                if "ema_20" in stock_ind.columns:
                    fig_candle.add_trace(
                        go.Scatter(x=stock_ind.index, y=stock_ind["ema_20"], line=dict(color="#00C4DF", width=1.5), name="20 EMA"),
                        row=1,
                        col=1,
                    )
                if "ema_50" in stock_ind.columns:
                    fig_candle.add_trace(
                        go.Scatter(x=stock_ind.index, y=stock_ind["ema_50"], line=dict(color="#FFBB28", width=1.5), name="50 EMA"),
                        row=1,
                        col=1,
                    )

                if "rsi" in stock_ind.columns:
                    fig_candle.add_trace(
                        go.Scatter(x=stock_ind.index, y=stock_ind["rsi"], line=dict(color="#9254DE", width=1.5), name="RSI"),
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
        "Scans Indian market leaders for **Relative Strength Momentum, EMA Alignment, and Breakouts**."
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
    st.subheader("📘 How High-Alpha (30-40%+ CAGR) Strategies Work")

    st.markdown(
        """
        ### 1. High-Alpha Relative Strength (RS) Momentum
        - **100% Capital Efficiency:** Focuses capital into the top 3 market leaders with highest 3-month Rate-of-Change.
        - **Compounding:** Position sizing compounds as equity grows.
        - **Fast Trailing:** Protects profits with dynamic ATR trailing stops.

        ### 2. Nifty / BankNifty 2-Way FnO Directional Trend
        - **Trades Both Ways:** Goes LONG in bull markets and SHORT in bear markets/crashes (e.g. 2008 & 2020).
        - **High Liquidity:** Zero impact cost / slippage issues compared to illiquid individual stocks.
        """
    )
