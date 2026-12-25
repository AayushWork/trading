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
from src.strategies.pattern_breakout import ChampionshipPatternBreakout
from src.risk.risk_manager import RiskManager
from src.backtest.backtester import Backtester
from src.screener.screener import (
    StockScreener,
    DEFAULT_UNIVERSE,
    NIFTY_500_MOMENTUM_GROWTH,
    NIFTY_50_BLUECHIPS,
    LIQUID_ETFS,
)
from src.execution.runner import AutonomousTradingAgent
from src.utils.port_cleaner import register_exit_cleanup

register_exit_cleanup()

FULL_UNIVERSE = ["^NSEI", "^NSEBANK"] + DEFAULT_UNIVERSE

# Page layout configuration
st.set_page_config(
    page_title="Algo Trading System & Tax-Adjusted Research Lab",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.title("📈 Zerodha Algo Trading System & Tax-Adjusted Research Lab")
st.markdown(
    "Backtest high-alpha strategies with **real Indian statutory charges (STT, GST, Stamp Duty, DP charges) and capital gains tax (20% STCG / 30% FnO)** deducted."
)

# ------------------------------------------------------------------------------
# Sidebar Controls
# ------------------------------------------------------------------------------
st.sidebar.header("⚙️ Strategy & Asset Universe")

selected_tab = st.sidebar.radio(
    "Navigation",
    [
        "⚡ Zerodha Live Execution & Bot Control",
        "📊 Multi-Period Performance Matrix",
        "🔍 Interactive Custom Backtest",
        "📡 Live Stock Screener",
        "📘 Championship Playbooks Guide",
    ],
    index=0,
)

st.sidebar.markdown("---")
st.sidebar.subheader("🎯 Strategy Selector")
selected_strat_name = st.sidebar.selectbox(
    "Choose Strategy Engine",
    [
        "👑 US Investing Champions: Minervini VCP & Breakout Anticipation (25-35%+ CAGR)",
        "🚀 High-Alpha Relative Strength Momentum (Target 25-35%+ CAGR)",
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
        "🌐 Complete Nifty 500 Index (All 500 Official Stocks - Zero Bias)",
        "🚀 Nifty 500 High-Growth Multibaggers (Trent, Dixon, Polycab, Titan...)",
        "📊 Liquid Sectoral & Index ETFs (NIFTYBEES, JUNIORBEES...)",
        "🏆 Nifty 50 Mega-Cap Bluechips (Reliance, TCS, HDFC...)",
        "⚡ Nifty 50 & BankNifty Futures (^NSEI, ^NSEBANK)",
    ],
    index=0,
)

if "Complete Nifty 500" in universe_preset:
    active_default_symbols = StockScreener.get_nifty_500_symbols()
elif "Multibaggers" in universe_preset:
    active_default_symbols = NIFTY_500_MOMENTUM_GROWTH
elif "ETFs" in universe_preset:
    active_default_symbols = LIQUID_ETFS
elif "Futures" in universe_preset:
    active_default_symbols = ["^NSEI", "^NSEBANK"]
else:
    active_default_symbols = NIFTY_50_BLUECHIPS

st.sidebar.markdown("---")
st.sidebar.subheader("💰 Capital, Sizing & Tax Settings")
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

st.sidebar.markdown("---")
st.sidebar.subheader("🏛️ Tax & Charges Settings")
stcg_tax_rate = st.sidebar.number_input("Equity STCG Tax Rate (%)", min_value=0.0, max_value=40.0, value=20.0, step=1.0) / 100.0
fno_tax_rate = st.sidebar.number_input("FnO Income Tax Rate (%)", min_value=0.0, max_value=40.0, value=30.0, step=1.0) / 100.0

# Initialize Strategy
if "Minervini" in selected_strat_name:
    strategy = ChampionshipPatternBreakout()
elif "High-Alpha" in selected_strat_name:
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
    st.subheader(f"📊 Quantitative Multi-Period Study (Net of Taxes & Charges): {strategy.name}")
    st.markdown(
        f"Evaluates how ₹{initial_capital:,.0f} starting capital compounds across **5, 10, 15, 20, and 25-year horizons** with **Brokerage, STT, Exchange charges, GST, Stamp duty, DP charges, and {stcg_tax_rate*100:.0f}% STCG / {fno_tax_rate*100:.0f}% FnO Tax** deducted."
    )

    if st.button("🚀 Run Multi-Period Horizon Study", type="primary"):
        with st.spinner("Downloading multi-decade data & calculating net tax-adjusted returns..."):
            periods = [
                ("Last 5 Years (2021-2026)", 2021),
                ("Last 10 Years (2016-2026)", 2016),
                ("Last 15 Years (2011-2026)", 2011),
                ("Last 20 Years (2006-2026)", 2006),
                ("Last 25+ Years (2000-2026)", 2000),
            ]

            p_bar = st.progress(0, text="Fetching historical data for multi-period study...")

            def _on_multi_progress(completed, total, sym):
                pct = int((completed / total) * 100)
                p_bar.progress(pct, text=f"Downloading historical data [{completed}/{total}]: {sym}")

            full_data_feed = data_mgr.get_multi_decade_batch(
                active_default_symbols,
                datetime(2000, 1, 1),
                datetime.now(),
                progress_callback=_on_multi_progress,
            )
            p_bar.empty()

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
                        equity_stcg_rate=stcg_tax_rate,
                        fno_tax_rate=fno_tax_rate,
                    )
                    res = backtester.run(period_feed)
                    if res:
                        matrix_results.append(
                            {
                                "Time Horizon": label,
                                "Start Capital": f"₹{initial_capital:,.0f}",
                                "Gross Value": f"₹{res['final_portfolio_value']:,.2f}",
                                "Charges Paid": f"₹{res['total_charges_paid']:,.2f}",
                                "Tax Paid": f"₹{res['tax_paid']:,.2f}",
                                "Net Value (Post-Tax)": f"₹{res['net_final_value_after_tax']:,.2f}",
                                "Gross CAGR": f"{res['gross_cagr_pct']:.2f}%",
                                "Net CAGR (Post-Tax)": f"{res['cagr_pct']:.2f}%",
                                "Max Drawdown": f"{res['max_drawdown_pct']:.2f}%",
                                "Trades": res["total_trades"],
                                "Profit Factor": f"{res['profit_factor']:.2f}",
                            }
                        )

        if matrix_results:
            st.success("✅ Multi-Horizon Analysis (Net of Charges & Taxes) Complete!")
            st.markdown("### 🏆 Tax & Charges Adjusted Performance Summary")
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
            p_bar_custom = st.progress(0, text="Fetching historical data for backtest...")

            def _on_custom_progress(completed, total, sym):
                pct = int((completed / total) * 100)
                p_bar_custom.progress(pct, text=f"Downloading historical data [{completed}/{total}]: {sym}")

            data_feed = data_mgr.get_multi_decade_batch(
                selected_symbols,
                from_date,
                to_date,
                progress_callback=_on_custom_progress,
            )
            p_bar_custom.empty()

            backtester = Backtester(
                strategy=strategy,
                risk_manager=risk_mgr,
                initial_capital=initial_capital,
                equity_stcg_rate=stcg_tax_rate,
                fno_tax_rate=fno_tax_rate,
            )
            results = backtester.run(data_feed)

        if results:
            st.success("✅ Backtest Simulation Completed!")

            # Row 1: Net of Tax & Charges
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Net Portfolio Value (Post-Tax)", f"₹{results['net_final_value_after_tax']:,.2f}", f"{results['total_net_return_pct']:+.1f}% Net")
            c2.metric("Net Annualized CAGR", f"{results['cagr_pct']:.2f}%")
            c3.metric("Total Tax Paid (STCG/FnO)", f"₹{results['tax_paid']:,.2f}")
            c4.metric("Total Statutory Charges Paid", f"₹{results['total_charges_paid']:,.2f}")

            # Row 2: Secondary Performance Metrics
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Gross Portfolio Value", f"₹{results['final_portfolio_value']:,.2f}")
            m2.metric("Gross CAGR", f"{results['gross_cagr_pct']:.2f}%")
            m3.metric("Max Drawdown", f"{results['max_drawdown_pct']:.2f}%", delta_color="inverse")
            m4.metric("Profit Factor / Win Rate", f"{results['profit_factor']:.2f} ({results['win_rate_pct']:.1f}%)")

            eq_df = results.get("equity_df")
            if eq_df is not None and not eq_df.empty:
                st.markdown("### 📈 Portfolio Equity Growth vs Capital")
                fig_eq = go.Figure()
                fig_eq.add_trace(
                    go.Scatter(
                        x=eq_df.index,
                        y=eq_df["portfolio_value"],
                        mode="lines",
                        name="Gross Portfolio Value (₹)",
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
        "Scans market universe for **VCP Squeezes, Relative Strength Momentum, and Stage 2 Breakouts**."
    )

    st.caption(f"Currently selected basket: **{universe_preset}** ({len(active_default_symbols)} symbols)")

    if st.button("🔄 Scan Universe Now", type="primary"):
        screener = StockScreener(data_manager=data_mgr, strategy=strategy)
        with st.spinner(f"Analyzing price action & indicators across {len(active_default_symbols)} stocks..."):
            screener_df = screener.scan_universe(active_default_symbols)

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
# TAB 4: Championship Playbooks Guide
# ------------------------------------------------------------------------------
# ------------------------------------------------------------------------------
# TAB: Zerodha Live Execution & Agent Control
# ------------------------------------------------------------------------------
elif selected_tab == "⚡ Zerodha Live Execution & Bot Control":
    st.subheader("⚡ Autonomous Zerodha Trading Bot & Execution Control")
    st.markdown(
        "Manage morning Kite Connect authentication (password entered securely in official Zerodha portal), execute automated risk-sized entries, and monitor real-time trailing stops."
    )

    if "agent" not in st.session_state:
        st.session_state.agent = AutonomousTradingAgent(
            initial_capital=initial_capital,
            max_positions=max_positions,
            strategy=strategy,
        )

    agent: AutonomousTradingAgent = st.session_state.agent
    agent.initial_capital = initial_capital
    agent.max_positions = max_positions
    agent.strategy = strategy

    # Section 1: Morning Authentication
    st.markdown("### 🔐 Step 1: Morning Session Authentication")
    auth_status = agent.initialize_auth()

    col_auth1, col_auth2 = st.columns([2, 1])

    with col_auth1:
        if auth_status.get("authenticated"):
            st.success("✅ **Kite Connect Authenticated for Today!** Session access token is active and valid.")
        else:
            login_url = auth_status.get("login_url", "#")
            st.warning("⚠️ **New Daily Session Required**: Click below to login via official Zerodha portal.")
            
            # Start background callback listener
            agent.auth_mgr.start_callback_listener(port=5000)
            
            st.markdown(
                f"""
                <a href="{login_url}" target="_blank">
                    <button style="background-color:#FF5722; color:white; padding:10px 24px; border:none; border-radius:6px; font-weight:bold; cursor:pointer;">
                        🔗 1-Click Login to Zerodha Kite (Official Portal)
                    </button>
                </a>
                <p style="font-size:0.85em; color:#888; margin-top:8px;">
                    Enter your Zerodha password & OTP directly on Zerodha.com. Our local receiver will automatically catch the token!
                </p>
                """,
                unsafe_allow_html=True,
            )

    with col_auth2:
        if not auth_status.get("authenticated"):
            req_token_input = st.text_input("Or Paste Request Token manually:", placeholder="e.g. 8k3j4n2...")
            if st.button("Submit Token"):
                if req_token_input:
                    res = agent.authenticate_with_request_token(req_token_input.strip())
                    if res.get("success"):
                        st.success("✅ Authenticated!")
                        st.rerun()
                    else:
                        st.error(f"❌ Failed: {res.get('error')}")

    st.markdown("---")

    # Section 2: Account Margins & Mode Controls
    st.markdown("### 📊 Step 2: Live Account & Execution Mode")
    account = agent.get_account_overview()

    acc1, acc2, acc3, acc4 = st.columns(4)
    acc1.metric("Trading Mode", agent.mode.upper())
    acc2.metric("Available Capital", f"₹{account['available_cash']:,.2f}")
    acc3.metric("Portfolio Value", f"₹{account['portfolio_value']:,.2f}")
    acc4.metric("Strategy", strategy.name)

    mode_choice = st.radio("Choose Execution Target:", ["Paper Simulation (Zero-Risk Dry Run)", "Live Kite Connect (Real NSE Orders)"], horizontal=True)
    agent.mode = "live" if "Live" in mode_choice else "paper"
    agent.order_mgr.mode = agent.mode

    st.markdown("---")

    # Section 3: Autonomous Actions & Bot Watchdog
    st.markdown("### 🚀 Step 3: Bot Controls & Execution")

    act_col1, act_col2, act_col3 = st.columns(3)
    with act_col1:
        if st.button("▶ Run Watchlist Scan & Execute Entries", type="primary"):
            with st.spinner("Screening Nifty 500 universe for breakout signals & checking risk limits..."):
                trades = agent.scan_and_execute(active_default_symbols)
                if trades:
                    st.success(f"✅ Executed {len(trades)} trade(s)!")
                else:
                    st.info("No actionable breakout triggers met risk-reward rules at this time.")

    with act_col2:
        if st.button("🔄 Update Open Positions & Trailing Stops"):
            with st.spinner("Checking LTP and adjusting trailing stop-losses..."):
                updated = agent.update_positions_and_stops()
                if updated:
                    st.success(f"Updated {len(updated)} position(s).")
                else:
                    st.info("No active open positions to update.")

    with act_col3:
        if st.button("🚨 Emergency Square-Off (Exit All)"):
            with st.spinner("Sending market exit orders for all open positions..."):
                closed = agent.emergency_square_off_all()
                st.warning(f"🚨 Square-Off Complete: Closed {closed} positions.")

    # Section 4: Active Open Positions Table
    st.markdown("### 💼 Active Open Positions")
    open_positions = agent.paper_broker.positions if agent.mode == "paper" else {}
    if open_positions:
        pos_data = [
            {
                "Symbol": p.symbol,
                "Quantity": p.quantity,
                "Entry Price": f"₹{p.entry_price:,.2f}",
                "Current Price": f"₹{p.current_price:,.2f}",
                "Trailing SL": f"₹{p.stop_loss:,.2f}",
                "Unrealized P&L (₹)": f"₹{p.unrealized_pnl:+,.2f}",
                "Return (%)": f"{p.return_pct:+.2f}%",
            }
            for p in open_positions.values()
        ]
        st.dataframe(pd.DataFrame(pos_data))
    else:
        st.info("No active positions currently open. Capital is 100% in cash.")

    # Section 5: Real-Time Execution Log
    st.markdown("### 📜 Real-Time Bot Activity Log")
    if agent.activity_logs:
        log_df = pd.DataFrame(agent.activity_logs[::-1])  # Show newest first
        st.dataframe(log_df)
    else:
        st.caption("No activity logged yet today.")


# ------------------------------------------------------------------------------
# TAB 4: Championship Playbooks Guide
# ------------------------------------------------------------------------------
elif selected_tab == "📘 Championship Playbooks Guide":
    st.subheader("📘 Playbooks of World-Class Investing Champions")

    st.markdown(
        """
        ### 1. Indian Market Statutory Charges Deducted in Backtests
        - **Securities Transaction Tax (STT):** 0.1% on delivery Buy & Sell / 0.02% on Futures Sell.
        - **Exchange Turnover Charges (NSE):** 0.00297% Equity / 0.00173% Futures.
        - **GST:** 18% on (Brokerage + Exchange Charges + SEBI Charges).
        - **Stamp Duty:** 0.015% Delivery / 0.002% Futures.
        - **CDSL Depository Participant (DP) Charges:** ₹15.34 per delivery sell day.
        - **Capital Gains Tax:** 20% Short Term Capital Gains (STCG) on Equity / 30% on FnO profits.
        """
    )
