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
from src.screener.screener import (
    StockScreener,
    DEFAULT_UNIVERSE,
    NIFTY_500_MOMENTUM_GROWTH,
    NIFTY_50_BLUECHIPS,
    LIQUID_ETFS,
)

FULL_UNIVERSE = ["^NSEI", "^NSEBANK"] + DEFAULT_UNIVERSE

# Page layout configuration
st.set_page_config(
    page_title="Algo Trading System & Multi-Decade Research Lab",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.title("📈 Zerodha Algo Trading System & Multi-Decade Research Lab")
st.markdown(
    "Backtest high-alpha momentum across **5Y, 10Y, 15Y, 20Y, and 25Y windows** on Nifty 500 Multibaggers, Sectoral ETFs, and Bluechips."
)

# ------------------------------------------------------------------------------
# Sidebar Controls
# ------------------------------------------------------------------------------
st.sidebar.header("⚙️ Strategy & Asset Universe")

selected_tab = st.sidebar.radio(
    "Navigation",
    ["📊 Multi-Period Performance Matrix", "🔍 Interactive Custom Backtest", "📡 Live Stock Screener", "📘 Strategy & Alpha Guide"],
)

st.sidebar.markdown("---")
st.sidebar.subheader("🎯 Strategy Selector")
selected_strat_name = st.sidebar.selectbox(
    "Choose Strategy Engine",
    [
        "🚀 High-Alpha Relative Strength (Target 25-35%+ CAGR)",
        "⚡ Nifty/BankNifty 2-Way FnO Trend (Long & Short)",
        "🛡️ Conservative Swing Breakout (Low Drawdown)",
    ],
    index=0,
)

st.sidebar.markdown("---")
st.sidebar.subheader("🌐 Asset Universe Preset")
universe_preset = st.sidebar.selectbox(
    "Select Stock/ETF Basket",
    [
        "🚀 Nifty 500 High-Growth Multibaggers (Trent, Dixon, Polycab, Titan...)",
        "📊 Liquid Sectoral & Index ETFs (NIFTYBEES, JUNIORBEES...)",
        "🏆 Nifty 50 Mega-Cap Bluechips (Reliance, TCS, HDFC...)",
        "⚡ Nifty 50 & BankNifty Futures (^NSEI, ^NSEBANK)",
    ],
    index=0,
)

if "Multibaggers" in universe_preset:
    active_default_symbols = NIFTY_500_MOMENTUM_GROWTH
elif "ETFs" in universe_preset:
    active_default_symbols = LIQUID_ETFS
elif "Futures" in universe_preset:
    active_default_symbols = ["^NSEI", "^NSEBANK"]
else:
    active_default_symbols = NIFTY_50_BLUECHIPS

st.sidebar.markdown("---")
st.sidebar.subheader("💰 Capital & Sizing Settings")
initial_capital = st.sidebar.number_input(
    "Initial Capital (₹)",
    min_value=10000.0,
    max_value=10000000.0,
    value=float(config.risk.initial_capital),
    step=10000.0,
)
max_positions = st.sidebar.slider(
    "Max Open Positions (Capital Split)", min_value=1, max_value=6, value=3, step=1
)

# Initialize Strategy
if "High-Alpha" in selected_strat_name:
    strategy = RelativeStrengthMomentum()
elif "FnO" in selected_strat_name:
    strategy = FnODirectionalMomentum()
else:
    strategy = EMAMomentumBreakout(params={"exit_mode": "trailing"})

# Initialize Managers
data_mgr = HistoricalDataManager()
risk_cfg = RiskConfig(
    initial_capital=initial_capital,
    max_open_positions=max_positions,
)
setattr(risk_cfg, "sizing_mode", "full_capital")
risk_mgr = RiskManager(risk_cfg, "full_capital")


# ------------------------------------------------------------------------------
# TAB 1: Multi-Period Performance Matrix (5Y, 10Y, 15Y, 20Y, 25Y)
# ------------------------------------------------------------------------------
if selected_tab == "📊 Multi-Period Performance Matrix":
    st.subheader(f"📊 Quantitative Multi-Period Horizon Study ({strategy.name})")
    st.markdown(
        f"Evaluates how ₹{initial_capital:,.0f} starting capital compounds across **5, 10, 15, 20, and 25-year horizons** on the selected basket."
    )

    if st.button("🚀 Run Multi-Period Horizon Study", type="primary"):
        with st.spinner("Downloading multi-decade historical data & running multi-horizon simulations..."):
            periods = [
                ("Last 5 Years (2021-2026)", 2021),
                ("Last 10 Years (2016-2026)", 2016),
                ("Last 15 Years (2011-2026)", 2011),
                ("Last 20 Years (2006-2026)", 2006),
                ("Last 25+ Years (2000-2026)", 2000),
            ]

            full_data_feed = {}
            for sym in active_default_symbols:
                df = data_mgr.get_multi_decade_data(sym, datetime(2000, 1, 1), datetime.now())
                if not df.empty:
                    full_data_feed[sym] = df

            matrix_results = []
            for label, s_year in periods:
                start_dt = pd.to_datetime(f"{s_year}-01-01")
                period_feed = {s: df.loc[start_dt:].copy() for s, df in full_data_feed.items() if len(df.loc[start_dt:]) > 50}

                if period_feed:
                    period_risk_mgr = RiskManager(risk_cfg, "full_capital")
                    backtester = Backtester(
                        strategy=strategy,
                        risk_manager=period_risk_mgr,
                        initial_capital=initial_capital,
                    )
                    res = backtester.run(period_feed)
                    if res:
                        matrix_results.append(
                            {
                                "Time Horizon": label,
                                "Starting Capital": f"₹{initial_capital:,.0f}",
                                "Final Portfolio Value": f"₹{res['final_portfolio_value']:,.2f}",
                                "Total Return (%)": f"{res['total_return_pct']:+,.1f}%",
                                "Annualized CAGR (%)": f"{res['cagr_pct']:.2f}%",
                                "Max Drawdown (%)": f"{res['max_drawdown_pct']:.2f}%",
                                "Win Rate (%)": f"{res['win_rate_pct']:.1f}%",
                                "Total Trades": res["total_trades"],
                                "Profit Factor": f"{res['profit_factor']:.2f}",
                            }
                        )

        if matrix_results:
            st.success("✅ Multi-Horizon Analysis Complete!")
            st.markdown("### 🏆 Performance Summary by Time Horizon")
            st.dataframe(pd.DataFrame(matrix_results))


# ------------------------------------------------------------------------------
# TAB 2: Interactive Custom Backtest
# ------------------------------------------------------------------------------
elif selected_tab == "🔍 Interactive Custom Backtest":
    st.subheader(f"Historical Simulation: {strategy.name}")

    col1, col2, col3 = st.columns([2, 1, 1])
    with col1:
        selected_symbols = st.multiselect(
            "Select Tickers for Backtest",
            options=FULL_UNIVERSE,
            default=active_default_symbols,
        )
    with col2:
        start_year = st.selectbox(
            "Start Year",
            options=[2000, 2005, 2010, 2015, 2018, 2020, 2022],
            index=2,  # 2010
        )
    with col3:
        st.write("")
        st.write("")
        run_btn = st.button("🚀 Run Backtest", type="primary")

    from_date = datetime(start_year, 1, 1)
    to_date = datetime.now()

    if run_btn and selected_symbols:
        with st.spinner(f"Simulating {strategy.name} across ({start_year} - {to_date.year})..."):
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

            m1, m2, m3, m4, m5, m6 = st.columns(6)
            m1.metric("Final Value", f"₹{results['final_portfolio_value']:,.2f}", f"{results['total_return_pct']:+.1f}%")
            m2.metric("Annualized CAGR", f"{results['cagr_pct']:.2f}%")
            m3.metric("Max Drawdown", f"{results['max_drawdown_pct']:.2f}%", delta_color="inverse")
            m4.metric("Win Rate", f"{results['win_rate_pct']:.1f}%")
            m5.metric("Profit Factor", f"{results['profit_factor']:.2f}")
            m6.metric("Total Trades", f"{results['total_trades']}")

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
# TAB 3: Live Stock Screener
# ------------------------------------------------------------------------------
elif selected_tab == "📡 Live Stock Screener":
    st.subheader("📡 Real-Time Setup Screener (Nifty 500 Multibaggers & ETFs)")
    st.markdown(
        "Scans market universe for **Relative Strength Momentum, EMA Alignment, and Breakouts**."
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
# TAB 4: Strategy & Alpha Guide
# ------------------------------------------------------------------------------
elif selected_tab == "📘 Strategy & Alpha Guide":
    st.subheader("📘 Why Midcap Multibaggers & ETFs Outperform Mega-Caps")

    st.markdown(
        """
        ### 1. The Nifty 50 Cap vs. Midcap 150 Growth
        - **Nifty 50 Mega-Caps:** Heavy mature conglomerates (TCS, Reliance, HDFC Bank) have a natural growth ceiling (~11%–14% CAGR).
        - **Nifty 500 / Midcap Momentum:** Leaders like Trent, Dixon, Polycab, and Persistent grow earnings at 25%–40%+ annually, yielding massive multi-year trend runs.

        ### 2. Sectoral & Thematic ETFs
        - Liquid ETFs like **NIFTYBEES**, **JUNIORBEES** (Nifty Next 50), **BANKBEES**, and **ITBEES** provide clean, zero-company-risk momentum compounding.
        """
    )
