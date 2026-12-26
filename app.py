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
from src.strategies.adaptive_meta import AdaptiveChampionEngine, MarketRegime
from src.risk.risk_manager import RiskManager
from src.backtest.backtester import Backtester
from src.backtest.rotation_backtest import rotation_backtest
from src.strategies.momentum_rotation import TOP_N, suggest_top_n
from src.screener.screener import (
    StockScreener,
    DEFAULT_UNIVERSE,
    NIFTY_500_MOMENTUM_GROWTH,
    NIFTY_50_BLUECHIPS,
    LIQUID_ETFS,
)
from src.execution.runner import AutonomousTradingAgent
from src.utils.port_cleaner import register_exit_cleanup, CALLBACK_PORT

register_exit_cleanup()

# Page layout configuration
st.set_page_config(
    page_title="Zerodha Algo Trading Terminal & Research Lab",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.title("⚡ Zerodha Algo Trading Terminal & Tax-Adjusted Research Lab")
st.markdown(
    "Daily-bar swing trading on **Zerodha Kite Connect** with Cloud GTT stop-losses, plus a backtest lab with Zerodha charges and Indian capital gains tax. Backtests are simulations, not forecasts."
)

# Custom CSS for Large, Prominent Button-Like Navigation Tabs (Equally Distributed Width)
st.markdown(
    """
    <style>
    /* Main container for tabs */
    .stTabs [data-baseweb="tab-list"],
    div[data-baseweb="tab-list"] {
        display: flex !important;
        width: 100% !important;
        gap: 12px !important;
        background-color: #0E1117 !important;
        padding: 8px 10px !important;
        border-radius: 12px !important;
        border: 1px solid #1F2430 !important;
        margin-bottom: 1.2rem !important;
    }
    /* Individual tab buttons */
    .stTabs [data-baseweb="tab"],
    .stTabs button[data-baseweb="tab"],
    div[data-baseweb="tab"],
    button[data-baseweb="tab"] {
        flex: 1 1 0 !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
        text-align: center !important;
        height: 52px !important;
        padding: 10px 16px !important;
        border-radius: 10px !important;
        background-color: #1A1F2C !important;
        color: #C2CBD8 !important;
        border: 1px solid #2D3446 !important;
        transition: all 0.2s ease-in-out !important;
        white-space: nowrap !important;
        cursor: pointer !important;
    }
    /* Hover state */
    .stTabs [data-baseweb="tab"]:hover,
    .stTabs button[data-baseweb="tab"]:hover {
        background-color: #2D3446 !important;
        color: #FFFFFF !important;
        border-color: #3E475E !important;
        transform: translateY(-1px) !important;
    }
    /* Active selected tab button */
    .stTabs [data-baseweb="tab"][aria-selected="true"],
    .stTabs button[data-baseweb="tab"][aria-selected="true"] {
        background-color: #FF5722 !important;
        color: #FFFFFF !important;
        border-color: #FF7043 !important;
        box-shadow: 0 4px 16px rgba(255, 87, 34, 0.45) !important;
    }
    /* Typography inside tab button */
    .stTabs [data-baseweb="tab"] p,
    .stTabs [data-baseweb="tab"] span,
    .stTabs [data-baseweb="tab"] div,
    .stTabs button[data-baseweb="tab"] p,
    .stTabs button[data-baseweb="tab"] span,
    .stTabs button[data-baseweb="tab"] div {
        font-size: 1.15rem !important;
        font-weight: 700 !important;
        margin: 0 !important;
        padding: 0 !important;
        color: inherit !important;
    }
    /* Hide the default underline and highlight bars */
    .stTabs [data-baseweb="tab-border"],
    .stTabs [data-baseweb="tab-highlight"],
    div[data-baseweb="tab-border"],
    div[data-baseweb="tab-highlight"] {
        display: none !important;
        visibility: hidden !important;
    }

    /* Blue Watchlist Scan Button (Large & Prominent) */
    div[data-testid="stElementContainer"]:has(.scan-blue-marker) + div[data-testid="stElementContainer"] button,
    .scan-blue-btn button {
        background: linear-gradient(135deg, #1E88E5 0%, #1565C0 100%) !important;
        background-color: #1976D2 !important;
        color: #FFFFFF !important;
        border: 1px solid #2196F3 !important;
        font-size: 1.15rem !important;
        font-weight: 700 !important;
        padding: 12px 32px !important;
        min-height: 50px !important;
        border-radius: 10px !important;
        box-shadow: 0 4px 14px rgba(25, 118, 210, 0.4) !important;
        transition: all 0.2s ease-in-out !important;
        cursor: pointer !important;
    }
    div[data-testid="stElementContainer"]:has(.scan-blue-marker) + div[data-testid="stElementContainer"] button:hover,
    .scan-blue-btn button:hover {
        background: linear-gradient(135deg, #2196F3 0%, #1976D2 100%) !important;
        background-color: #2196F3 !important;
        border-color: #64B5F6 !important;
        color: #FFFFFF !important;
        transform: translateY(-2px) !important;
        box-shadow: 0 6px 18px rgba(33, 150, 243, 0.55) !important;
    }
    div[data-testid="stElementContainer"]:has(.scan-blue-marker) + div[data-testid="stElementContainer"] button p,
    div[data-testid="stElementContainer"]:has(.scan-blue-marker) + div[data-testid="stElementContainer"] button span,
    div[data-testid="stElementContainer"]:has(.scan-blue-marker) + div[data-testid="stElementContainer"] button div,
    .scan-blue-btn button p, .scan-blue-btn button span {
        font-size: 1.15rem !important;
        font-weight: 700 !important;
        color: #FFFFFF !important;
    }

    /* Master 1-Click Buy Large Green Button */
    div[data-testid="stElementContainer"]:has(.buy-green-large-marker) + div[data-testid="stElementContainer"] button,
    .buy-green-large-btn button {
        background: linear-gradient(135deg, #00C853 0%, #009624 100%) !important;
        background-color: #00C853 !important;
        color: #FFFFFF !important;
        border: 1px solid #00E676 !important;
        font-size: 1.15rem !important;
        font-weight: 700 !important;
        padding: 12px 32px !important;
        min-height: 50px !important;
        border-radius: 10px !important;
        box-shadow: 0 4px 14px rgba(0, 200, 83, 0.4) !important;
        transition: all 0.2s ease-in-out !important;
        cursor: pointer !important;
    }
    div[data-testid="stElementContainer"]:has(.buy-green-large-marker) + div[data-testid="stElementContainer"] button:hover,
    .buy-green-large-btn button:hover {
        background: linear-gradient(135deg, #00E676 0%, #00C853 100%) !important;
        background-color: #00E676 !important;
        border-color: #B9F6CA !important;
        color: #FFFFFF !important;
        transform: translateY(-2px) !important;
        box-shadow: 0 6px 18px rgba(0, 230, 118, 0.55) !important;
    }
    div[data-testid="stElementContainer"]:has(.buy-green-large-marker) + div[data-testid="stElementContainer"] button p,
    div[data-testid="stElementContainer"]:has(.buy-green-large-marker) + div[data-testid="stElementContainer"] button span,
    div[data-testid="stElementContainer"]:has(.buy-green-large-marker) + div[data-testid="stElementContainer"] button div,
    .buy-green-large-btn button p, .buy-green-large-btn button span {
        font-size: 1.15rem !important;
        font-weight: 700 !important;
        color: #FFFFFF !important;
    }

    /* Individual Candidate Row Buy Green Buttons */
    div[data-testid="stElementContainer"]:has(.buy-green-row-marker) + div[data-testid="stElementContainer"] button,
    .buy-green-btn button {
        background: linear-gradient(135deg, #00C853 0%, #009624 100%) !important;
        background-color: #00C853 !important;
        color: #FFFFFF !important;
        border: 1px solid #00E676 !important;
        font-size: 1.0rem !important;
        font-weight: 700 !important;
        padding: 8px 16px !important;
        min-height: 38px !important;
        border-radius: 8px !important;
        box-shadow: 0 2px 8px rgba(0, 200, 83, 0.35) !important;
        transition: all 0.2s ease-in-out !important;
        cursor: pointer !important;
        white-space: nowrap !important;
    }
    div[data-testid="stElementContainer"]:has(.buy-green-row-marker) + div[data-testid="stElementContainer"] button:hover,
    .buy-green-btn button:hover {
        background: linear-gradient(135deg, #00E676 0%, #00C853 100%) !important;
        background-color: #00E676 !important;
        border-color: #B9F6CA !important;
        color: #FFFFFF !important;
        transform: translateY(-1px) !important;
        box-shadow: 0 4px 12px rgba(0, 230, 118, 0.5) !important;
    }
    div[data-testid="stElementContainer"]:has(.buy-green-row-marker) + div[data-testid="stElementContainer"] button p,
    div[data-testid="stElementContainer"]:has(.buy-green-row-marker) + div[data-testid="stElementContainer"] button span,
    div[data-testid="stElementContainer"]:has(.buy-green-row-marker) + div[data-testid="stElementContainer"] button div,
    .buy-green-btn button p, .buy-green-btn button span {
        font-size: 1.0rem !important;
        font-weight: 700 !important;
        color: #FFFFFF !important;
    }

    /* Candidate Table Header */
    .table-hdr {
        font-size: 1.02rem !important;
        font-weight: 700 !important;
        color: #94A3B8 !important;
        text-transform: uppercase !important;
        letter-spacing: 0.5px !important;
        padding: 2px 0 !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# ------------------------------------------------------------------------------
# Sidebar: Strategy & Market Universe Controls
# ------------------------------------------------------------------------------
st.sidebar.header("🎯 Strategy & Market Universe")

selected_strat_name = st.sidebar.selectbox(
    "Active Strategy Engine",
    [
        "🚀 Relative Strength Momentum (20 EMA reclaim)",
        "👑 Minervini-style VCP Breakout",
        "⚡ Nifty/BankNifty 2-Way FnO Trend (Long & Short)",
        "📈 EMA Trend Continuation (20/50/200 EMA)",
    ],
    index=0,
)

universe_preset = st.sidebar.selectbox(
    "Default Market Basket",
    [
        "🌐 Complete Nifty 500 Index (current constituents)",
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
st.sidebar.subheader("🏛️ Statutory Charges & Taxes")
stcg_tax_rate = st.sidebar.number_input("Equity STCG Tax Rate (%)", min_value=0.0, max_value=40.0, value=20.0, step=1.0) / 100.0
fno_tax_rate = st.sidebar.number_input("FnO Income Tax Rate (%)", min_value=0.0, max_value=40.0, value=30.0, step=1.0) / 100.0
st.sidebar.caption("Equity holdings over 12 months are taxed as LTCG: 12.5% above ₹1.25 lakh per financial year.")

st.sidebar.markdown("---")
st.sidebar.caption("Dashboard port: `http://localhost:8500` (see `.streamlit/config.toml`)")

# Initialize Strategy Object
if "Minervini" in selected_strat_name:
    strategy = ChampionshipPatternBreakout()
elif "Relative Strength" in selected_strat_name:
    strategy = RelativeStrengthMomentum()
elif "FnO" in selected_strat_name:
    strategy = FnODirectionalMomentum()
else:
    strategy = EMAMomentumBreakout()

data_mgr = HistoricalDataManager()


@st.cache_data(ttl=3600, show_spinner=False)
def load_index_history() -> pd.DataFrame:
    """Nifty 50 daily bars for the trend banner; empty frame if unavailable."""
    try:
        return HistoricalDataManager().get_multi_decade_data("^NSEI", datetime.now() - timedelta(days=600), datetime.now())
    except Exception:
        return pd.DataFrame()


def load_position_rows():
    """(rows, error) for open positions; live-mode API failures are returned instead of raised."""
    try:
        return st.session_state.agent.get_position_rows(), None
    except Exception as e:
        return [], str(e)


# Initialize Global Agent in Session State
if "agent" not in st.session_state:
    st.session_state.agent = AutonomousTradingAgent(
        initial_capital=float(config.risk.initial_capital),
        max_positions=3,
        strategy=strategy,
    )
    st.session_state.scan_candidates = []

agent: AutonomousTradingAgent = st.session_state.agent
agent.strategy = strategy

# ------------------------------------------------------------------------------
# Primary Navigation Tabs
# ------------------------------------------------------------------------------
tab_trading, tab_screener, tab_matrix, tab_backtest, tab_rotation, tab_guide = st.tabs(
    [
        "⚡ Zerodha Trading Terminal",
        "📡 Live Setup Screener",
        "📊 Multi-Period Horizon Matrix",
        "🔍 Custom Backtest Lab",
        "🔁 Momentum Rotation",
        "📘 Championship Guide",
    ]
)

# ==============================================================================
# TAB 1: Zerodha Live & Paper Trading Terminal
# ==============================================================================
with tab_trading:
    st.subheader("⚡ Zerodha Execution Terminal & Autonomous Bot Control")
    st.markdown(
        "Manage morning Kite Connect authentication, configure capital allocation, scan watchlists with manual confirmation, and monitor Cloud GTT trailing stops."
    )

    # 0. Market trend from the Nifty 50 index (^NSEI) — informational only, it does not gate signals
    regime_info = AdaptiveChampionEngine.classify_market_sentiment(load_index_history())
    score_text = f"{regime_info['score']}/100" if regime_info["score"] is not None else "n/a"
    st.markdown(
        f"""
        <div style="background-color: #121824; border: 1px solid #1E293B; border-left: 5px solid #00E676; border-radius: 10px; padding: 12px 18px; margin-bottom: 1.2rem;">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
                <div>
                    <span style="font-size: 0.85rem; color: #94A3B8; text-transform: uppercase; font-weight: 700; letter-spacing: 0.5px;">🌐 Nifty 50 Trend (20/50/200 EMA)</span>
                    <div style="font-size: 1.15rem; font-weight: 700; color: #FFFFFF; margin-top: 2px;">{regime_info['regime']} (Score: {score_text})</div>
                </div>
                <div style="text-align: right;">
                    <span style="font-size: 0.85rem; color: #94A3B8; font-weight: 600;">Suggested approach:</span>
                    <div style="font-size: 1.05rem; font-weight: 700; color: #00E676;">{regime_info['strategy_recommendation']}</div>
                </div>
            </div>
            <div style="font-size: 0.88rem; color: #C2CBD8; margin-top: 6px;">
                💡 {regime_info['details']}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 1. Morning Session Authentication (Placed at the VERY TOP for instant 1-click morning access)
    st.markdown("#### 1️⃣ Zerodha Kite Connect Morning Authentication")
    auth_status = agent.initialize_auth()
    account = agent.get_account_overview()
    col_auth1, col_auth2 = st.columns([2, 1])

    with col_auth1:
        if auth_status.get("authenticated"):
            st.success(f"🟢 **Zerodha Kite Connect Authenticated for Today!** Daily OAuth session is active (Connected: **{account.get('user_name', 'Kite User')}** | User ID: **{account.get('user_id', '')}**).")
        else:
            login_url = auth_status.get("login_url", "#")
            st.warning("⚠️ **Morning Daily Login Required**: Click below to login via official Zerodha portal.")
            listener = st.session_state.get("callback_listener")
            if listener is None or not listener.is_alive():
                st.session_state.callback_listener = agent.auth_mgr.start_callback_listener(port=CALLBACK_PORT)
            st.markdown(
                f"""
                <a href="{login_url}" target="_blank">
                    <button style="background-color:#FF5722; color:white; padding:12px 28px; border:none; border-radius:8px; font-size:1.05rem; font-weight:bold; cursor:pointer;">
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
        else:
            if st.button("🔄 Re-verify Auth Token"):
                st.rerun()

    st.markdown("---")

    # 2. Execution Mode Selection & Visual Banner
    st.markdown("#### 2️⃣ Execution Target Mode")
    mode_col1, mode_col2 = st.columns([1, 1])

    with mode_col1:
        current_mode_idx = 0 if agent.mode == "paper" else 1
        selected_mode = st.radio(
            "Select Order Execution Target:",
            [
                "🔵 Paper Simulation (Zero-Risk Dry Run)",
                "🟢 Live Kite Connect (Real NSE Orders)",
            ],
            index=current_mode_idx,
            horizontal=True,
        )
        new_mode = "live" if "Live" in selected_mode else "paper"
        if agent.mode != new_mode:
            agent.mode = new_mode
            agent.order_mgr.mode = new_mode
            st.rerun()

    with mode_col2:
        if agent.mode == "live":
            st.success("🟢 **LIVE MODE ACTIVE**: Orders will be sent to your real Zerodha trading account via Kite Connect API.")
        else:
            st.info("🔵 **PAPER MODE ACTIVE**: Orders will be executed in real-time simulation with exact Zerodha slippage & statutory charges.")

    st.markdown("---")

    # 3. Dedicated Capital, Sizing & Slot Allocation Settings
    st.markdown("#### 3️⃣ Capital Sizing & Allocation Control")
    cap_c1, cap_c2, cap_c3, cap_c4 = st.columns([1.5, 1, 1, 1])

    with cap_c1:
        trade_capital = st.number_input(
            "Account Capital (₹)",
            min_value=10000.0,
            max_value=100000000.0,
            value=float(agent.initial_capital),
            step=25000.0,
            help="Total trading capital allocated for position sizing.",
        )

    with cap_c2:
        trade_max_positions = st.slider(
            "Max Open Positions (Slots)",
            min_value=1,
            max_value=6,
            value=int(agent.max_positions),
            step=1,
            help="Concentrates capital into N discrete slots (e.g. 3 slots = 33.3% per stock).",
        )

    with cap_c3:
        slot_value = trade_capital / max(trade_max_positions, 1)
        st.metric("Capital per Slot", f"₹{slot_value:,.2f}")

    with cap_c4:
        st.write("")
        st.write("")
        if st.button("💾 Apply & Sync Capital", type="primary"):
            agent.set_capital(trade_capital, max_positions=trade_max_positions, reset_cash=True)
            st.success(f"✅ Capital synchronized to ₹{trade_capital:,.2f} across {trade_max_positions} slots!")
            st.rerun()

    st.markdown("---")

    # 4. Live Account Margins & Session Status
    st.markdown("#### 4️⃣ Account Status & Margins")
    account = agent.get_account_overview()

    acc1, acc2, acc3, acc4 = st.columns(4)
    acc1.metric("Trading Mode", agent.mode.upper())
    acc2.metric("Available Cash", f"₹{account['available_cash']:,.2f}")
    acc3.metric("Portfolio Value", f"₹{account['portfolio_value']:,.2f}")
    section4_rows, section4_error = load_position_rows()
    open_pos_count = len(section4_rows)
    acc4.metric("Occupied Slots", f"{open_pos_count} / {trade_max_positions}")
    if section4_error:
        st.warning(f"Could not read live holdings from Zerodha: {section4_error}")

    st.markdown("---")

    # 5. Interactive Watchlist Scan & Candidate Order Approval Workflow
    st.markdown("#### 5️⃣ Watchlist Scan & Buy Order Confirmation")
    st.caption("Step 1: Scan your universe for breakout candidates. Step 2: Review sized orders and approve execution with 1 click.")

    scan_btn_col1, scan_btn_col2 = st.columns([1.5, 3])
    with scan_btn_col1:
        st.markdown('<span class="scan-blue-marker" style="display:none;"></span><div class="scan-blue-btn">', unsafe_allow_html=True)
        if st.button("🔍 Run Watchlist Scan", key="scan_watchlist_btn"):
            with st.spinner(f"Scanning {len(active_default_symbols)} stocks for trade setups..."):
                signals = agent.screener.scan_and_generate_signals(active_default_symbols)
                st.session_state.scan_candidates = signals
                if signals:
                    st.success(f"Found {len(signals)} actionable breakout setup(s)!")
                else:
                    st.info("No actionable breakout triggers met entry criteria right now.")
        st.markdown('</div>', unsafe_allow_html=True)

    # Display Scan Candidates with Individual & Batch Execution Buttons
    candidates = st.session_state.get("scan_candidates", [])
    if candidates:
        st.markdown(f"##### 🎯 Actionable Breakout Setups ({len(candidates)} candidates found)")

        # Master batch execution button (Large Green Button)
        st.markdown('<span class="buy-green-large-marker" style="display:none;"></span><div class="buy-green-large-btn">', unsafe_allow_html=True)
        if st.button(f"⚡ 1-Click Buy Top {min(len(candidates), trade_max_positions)} Setups ({agent.mode.upper()})", key="batch_buy_setups_btn"):
            executed = 0
            for sig in candidates[:trade_max_positions]:
                res = agent.execute_single_signal(sig)
                if res:
                    executed += 1
            if executed > 0:
                st.success(f"🎉 Successfully executed {executed} trade(s) in {agent.mode.upper()} mode!")
                st.session_state.scan_candidates = []
                st.rerun()
        st.markdown('</div>', unsafe_allow_html=True)

        st.markdown("<div style='height:6px;'></div>", unsafe_allow_html=True)

        # Sleek, compact candidate table header with normalized font sizes
        hdr1, hdr2, hdr3, hdr4, hdr5, hdr6 = st.columns([1.6, 1.2, 1.2, 1.4, 2.4, 1.2], vertical_alignment="center")
        with hdr1:
            st.markdown("<div class='table-hdr'>Symbol / Ticker</div>", unsafe_allow_html=True)
        with hdr2:
            st.markdown("<div class='table-hdr'>Signal Close</div>", unsafe_allow_html=True)
        with hdr3:
            st.markdown(f"<div class='table-hdr'>{'Cloud GTT SL' if agent.mode == 'live' else 'Stop-Loss'}</div>", unsafe_allow_html=True)
        with hdr4:
            st.markdown("<div class='table-hdr'>Sized Order</div>", unsafe_allow_html=True)
        with hdr5:
            st.markdown("<div class='table-hdr'>Breakout Pattern</div>", unsafe_allow_html=True)
        with hdr6:
            st.markdown("<div class='table-hdr'>Action</div>", unsafe_allow_html=True)
        st.markdown("<div style='height:1px; background-color:#2D3446; margin:4px 0 6px 0;'></div>", unsafe_allow_html=True)

        # Individual candidate action rows with tight spacing and enlarged typography
        for idx, sig in enumerate(candidates):
            card1, card2, card3, card4, card5, card6 = st.columns([1.6, 1.2, 1.2, 1.4, 2.4, 1.2], vertical_alignment="center")

            check = agent.risk_mgr.calculate_position_size(
                entry_price=sig.entry_price,
                stop_loss=sig.stop_loss,
                target_price=sig.target_price,
                current_open_positions=open_pos_count,
                available_cash=account["available_cash"],
            )
            est_cost = check.quantity * sig.entry_price if check.is_allowed else 0.0

            with card1:
                st.markdown(f"<div style='font-size:1.12rem; font-weight:700; color:#FFFFFF; padding:2px 0;'>#{idx+1} {sig.symbol}</div>", unsafe_allow_html=True)
            with card2:
                st.markdown(f"<div style='font-size:1.08rem; font-weight:600; color:#E2E8F0; padding:2px 0;'>₹{sig.entry_price:,.2f}</div>", unsafe_allow_html=True)
            with card3:
                st.markdown(f"<div style='font-size:1.08rem; font-weight:700; color:#FF5252; padding:2px 0;'>₹{sig.stop_loss:,.2f}</div>", unsafe_allow_html=True)
            with card4:
                st.markdown(f"<div style='font-size:1.05rem; font-weight:600; color:#FFFFFF; padding:2px 0;'><span style='color:#00E676; font-weight:700;'>{check.quantity}</span> shs <span style='font-size:0.92rem; color:#A0AEC0;'>(₹{est_cost:,.0f})</span></div>", unsafe_allow_html=True)
            with card5:
                st.markdown(f"<div style='font-size:0.98rem; font-weight:500; color:#C2CBD8; line-height:1.35; padding:2px 0;'>{sig.reason}</div>", unsafe_allow_html=True)
            with card6:
                st.markdown('<span class="buy-green-row-marker" style="display:none;"></span><div class="buy-green-btn">', unsafe_allow_html=True)
                if st.button(f"🛒 Buy {sig.symbol}", key=f"buy_btn_{sig.symbol}_{idx}"):
                    res = agent.execute_single_signal(sig)
                    if res:
                        st.success(f"✅ Bought {sig.symbol} x {res['quantity']} shs @ ₹{res['price']:.2f}")
                        st.rerun()
                    else:
                        st.warning(f"⚠️ Sizing limit reached.")
                st.markdown('</div>', unsafe_allow_html=True)

            st.markdown("<div style='height:1px; background-color:#1A1F2C; margin:3px 0;'></div>", unsafe_allow_html=True)

    st.markdown("---")

    # 6. Active Open Positions & Trailing Stop Ratchet
    st.markdown("#### 6️⃣ Active Holdings & Trailing Stop Monitor")
    pos_action_col1, pos_action_col2 = st.columns([1, 1])

    with pos_action_col1:
        if st.button("🔄 Ratchet Trailing Stops Upward"):
            with st.spinner("Updating LTP and adjusting Cloud GTT trailing stops..."):
                updated = agent.update_positions_and_stops()
                if updated:
                    st.success(f"Updated {len(updated)} position trailing stop(s).")
                else:
                    st.info("No trailing stop adjustments needed right now.")

    with pos_action_col2:
        if st.button("🚨 Emergency Square-Off (Exit All Positions)"):
            with st.spinner("Closing all active positions at market price..."):
                closed = agent.emergency_square_off_all()
                st.warning(f"🚨 Square-Off Complete: Closed {closed} positions.")
                st.rerun()

    position_rows, position_error = load_position_rows()
    if position_error:
        st.error(f"Could not read live holdings from Zerodha: {position_error}")
    elif position_rows:
        pos_data = [
            {
                "Symbol": r["symbol"],
                "Quantity": r["quantity"],
                "Entry Price": f"₹{r['entry_price']:,.2f}",
                "Current Price": f"₹{r['current_price']:,.2f}",
                "Trailing SL": f"₹{r['stop_loss']:,.2f}" if r["stop_loss"] else "On Zerodha (GTT)",
                "Unrealized P&L (₹)": f"₹{r['pnl']:+,.2f}",
                "Return (%)": f"{r['return_pct']:+.2f}%",
            }
            for r in position_rows
        ]
        st.dataframe(pd.DataFrame(pos_data), use_container_width=True)
    else:
        st.info("No active holdings open currently. Capital is 100% in cash.")

    st.markdown("---")

    # 7. Real-Time Bot Audit Log
    st.markdown("#### 7️⃣ Bot Activity & Execution Audit Log")
    logs = getattr(agent, "activity_logs", [])
    if logs:
        log_df = pd.DataFrame(logs[::-1])
        st.dataframe(log_df, use_container_width=True)
    else:
        st.caption("No activity logged yet today.")


# ==============================================================================
# TAB 2: Live Stock Screener
# ==============================================================================
with tab_screener:
    st.subheader("📡 Setup Screener")
    st.markdown(
        f"Scans the selected basket with the active strategy (**{strategy.name}**) on Yahoo Finance daily bars."
    )
    st.caption(f"Currently selected basket: **{universe_preset}** ({len(active_default_symbols)} symbols)")

    if st.button("🔄 Scan Market Universe Now", type="primary"):
        screener = StockScreener(data_manager=data_mgr, strategy=strategy)
        with st.spinner(f"Analyzing price action & indicators across {len(active_default_symbols)} stocks..."):
            screener_df = screener.scan_universe(active_default_symbols)

        if not screener_df.empty:
            buy_triggers = screener_df[screener_df["Status"].str.contains("BUY")]
            uptrends = screener_df[screener_df["Status"].str.contains("STRONG UPTREND")]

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
                use_container_width=True,
            )
        else:
            st.info("No data returned for screener.")


# ==============================================================================
# TAB 3: Multi-Period Horizon Matrix
# ==============================================================================
with tab_matrix:
    st.subheader(f"📊 Multi-Period Horizon Performance Matrix: {strategy.name}")
    st.markdown(
        "Backtest compounding returns across **5, 10, 15, 20 and 25 year horizons** with Zerodha statutory charges (STT, GST, stamp duty, DP charges) and capital gains tax deducted. Uses today's index constituents, so results carry survivorship bias."
    )

    mat_c1, mat_c2 = st.columns([1, 1])
    with mat_c1:
        matrix_capital = st.number_input(
            "Matrix Initial Capital (₹)",
            min_value=10000.0,
            max_value=10000000.0,
            value=float(config.risk.initial_capital),
            step=10000.0,
        )
    with mat_c2:
        matrix_positions = st.slider("Matrix Sizing Slots", min_value=1, max_value=6, value=3, step=1)

    if st.button("🚀 Run Multi-Period Horizon Study", type="primary"):
        with st.spinner("Downloading multi-decade data & calculating net tax-adjusted returns..."):
            this_year = datetime.now().year
            periods = [(f"Last {n} Years ({this_year - n}-{this_year})", this_year - n) for n in (5, 10, 15, 20, 25)]

            # Load 2 extra years before the longest horizon so indicators are warmed up at each start date
            full_data_feed = data_mgr.get_multi_decade_batch(
                active_default_symbols,
                datetime(this_year - 25 - 2, 1, 1),
                datetime.now(),
            )

            matrix_results = []
            matrix_equity_curves = {}
            matrix_raw_res = {}

            for label, s_year in periods:
                start_dt = pd.to_datetime(f"{s_year}-01-01")
                period_feed = {s: df for s, df in full_data_feed.items() if len(df.loc[start_dt:]) > 50}

                if period_feed:
                    period_risk_cfg = RiskConfig(initial_capital=matrix_capital, max_open_positions=matrix_positions)
                    period_risk_mgr = RiskManager(period_risk_cfg, "full_capital")
                    backtester = Backtester(
                        strategy=strategy,
                        risk_manager=period_risk_mgr,
                        initial_capital=matrix_capital,
                        equity_stcg_rate=stcg_tax_rate,
                        fno_tax_rate=fno_tax_rate,
                    )
                    res = backtester.run(period_feed, start_date=start_dt)
                    if res:
                        matrix_results.append(
                            {
                                "Time Horizon": label,
                                "Start Capital": f"₹{matrix_capital:,.0f}",
                                "Gross Value (Pre-Charges)": f"₹{res['gross_portfolio_value_pre_charges']:,.2f}",
                                "Charges Paid (STT/GST/DP)": f"₹{res['total_charges_paid']:,.2f}",
                                "Net Value (Pre-Tax)": f"₹{res['final_portfolio_value']:,.2f}",
                                "Tax Paid": f"₹{res['tax_paid']:,.2f}",
                                "Net Value (Post-Tax & Charges)": f"₹{res['net_final_value_after_tax']:,.2f}",
                                "Gross CAGR": f"{res['gross_cagr_pct']:.2f}%",
                                "Net CAGR (Post-Tax)": f"{res['cagr_pct']:.2f}%",
                                "Max Drawdown": f"{res['max_drawdown_pct']:.2f}%",
                                "Trades": res["total_trades"],
                                "Profit Factor": f"{res['profit_factor']:.2f}",
                            }
                        )
                        eq_df = res.get("equity_df")
                        if eq_df is None or eq_df.empty:
                            eq_list = res.get("equity_curve", [])
                            if eq_list:
                                eq_df = pd.DataFrame(eq_list)
                                if "date" in eq_df.columns:
                                    eq_df.set_index("date", inplace=True)
                        matrix_equity_curves[label] = eq_df
                        matrix_raw_res[label] = res

            st.session_state.matrix_results = matrix_results
            st.session_state.matrix_equity_curves = matrix_equity_curves
            st.session_state.matrix_raw_res = matrix_raw_res

    saved_matrix_results = st.session_state.get("matrix_results", [])
    saved_equity_curves = st.session_state.get("matrix_equity_curves", {})
    saved_raw_res = st.session_state.get("matrix_raw_res", {})

    if saved_matrix_results:
        st.success("✅ Multi-Horizon Analysis Complete (net of brokerage, STT, GST, stamp duty, DP charges and capital gains tax)")
        st.markdown("### 🏆 Tax & Charges Adjusted Performance Summary")
        st.dataframe(pd.DataFrame(saved_matrix_results), use_container_width=True)
        st.caption("ℹ️ **Accounting Breakdown**: `Net Value (Post-Tax & Charges)` = `Gross Value (Pre-Charges)` − `Charges Paid (STT/GST/DP)` − `Tax Paid`. Charges are deducted on each trade fill; tax is computed per financial year on realized trades (STCG/LTCG).")

        st.markdown("---")
        st.markdown("### 📈 Multi-Horizon Visual Analytics & Equity Curves")

        chart_tab1, chart_tab2, chart_tab3 = st.tabs(
            [
                "📈 Multi-Horizon Equity Overlay",
                "🔍 Single Horizon Deep-Dive (Equity & Drawdown)",
                "📊 Final Capital & CAGR Comparisons",
            ]
        )

        with chart_tab1:
            st.markdown("#### 🚀 Compounding Trajectories Across Horizons (₹)")
            fig_overlay = go.Figure()
            colors = ["#00E676", "#2196F3", "#FF9800", "#E91E63", "#9C27B0"]

            for (lbl, eq_df), col in zip(saved_equity_curves.items(), colors):
                if eq_df is not None and not eq_df.empty:
                    fig_overlay.add_trace(
                        go.Scatter(
                            x=eq_df.index,
                            y=eq_df["portfolio_value"],
                            mode="lines",
                            name=lbl,
                            line=dict(color=col, width=2.2),
                            hovertemplate="%{x|%Y-%m-%d}<br><b>%{y:₹,.2f}</b><extra>" + lbl + "</extra>",
                        )
                    )

            fig_overlay.update_layout(
                template="plotly_dark",
                height=480,
                margin=dict(l=20, r=20, t=30, b=20),
                xaxis_title="Date",
                yaxis_title="Portfolio Value (₹)",
                hovermode="x unified",
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            )
            st.plotly_chart(fig_overlay, use_container_width=True)

        with chart_tab2:
            selected_horizon = st.selectbox(
                "Select Time Horizon to Inspect:",
                list(saved_equity_curves.keys()),
                index=0,
                key="horizon_chart_select",
            )
            sel_df = saved_equity_curves.get(selected_horizon)
            sel_res = saved_raw_res.get(selected_horizon, {})

            if sel_df is not None and not sel_df.empty:
                m_c1, m_c2, m_c3, m_c4, m_c5 = st.columns(5)
                m_c1.metric("Net Final Value", f"₹{sel_res.get('net_final_value_after_tax', 0):,.2f}")
                m_c2.metric("Net CAGR (Post-Tax)", f"{sel_res.get('cagr_pct', 0):.2f}%")
                m_c3.metric("Max Drawdown", f"{sel_res.get('max_drawdown_pct', 0):.2f}%")
                m_c4.metric("Win Rate", f"{sel_res.get('win_rate_pct', 0):.1f}%")
                m_c5.metric("Profit Factor", f"{sel_res.get('profit_factor', 0):.2f}")

                rolling_max = sel_df["portfolio_value"].cummax()
                drawdown_series = (sel_df["portfolio_value"] - rolling_max) / rolling_max * 100.0

                fig_deep = make_subplots(
                    rows=2,
                    cols=1,
                    shared_xaxes=True,
                    vertical_spacing=0.08,
                    row_heights=[0.7, 0.3],
                    subplot_titles=(f"Tax-Adjusted Equity Curve: {selected_horizon}", "Underwater Drawdown (%)"),
                )

                fig_deep.add_trace(
                    go.Scatter(
                        x=sel_df.index,
                        y=sel_df["portfolio_value"],
                        mode="lines",
                        name="Portfolio Value (₹)",
                        line=dict(color="#00E676", width=2.5),
                        fill="tozeroy",
                        fillcolor="rgba(0, 230, 118, 0.12)",
                        hovertemplate="%{x|%Y-%m-%d}<br>Value: <b>%{y:₹,.2f}</b><extra></extra>",
                    ),
                    row=1,
                    col=1,
                )

                fig_deep.add_trace(
                    go.Scatter(
                        x=sel_df.index,
                        y=drawdown_series,
                        mode="lines",
                        name="Drawdown (%)",
                        line=dict(color="#FF5252", width=1.5),
                        fill="tozeroy",
                        fillcolor="rgba(255, 82, 82, 0.2)",
                        hovertemplate="%{x|%Y-%m-%d}<br>Drawdown: <b>%{y:.2f}%</b><extra></extra>",
                    ),
                    row=2,
                    col=1,
                )

                fig_deep.update_layout(
                    template="plotly_dark",
                    height=520,
                    margin=dict(l=20, r=20, t=40, b=20),
                    showlegend=False,
                    hovermode="x unified",
                )
                fig_deep.update_yaxes(title_text="Portfolio Value (₹)", row=1, col=1)
                fig_deep.update_yaxes(title_text="Drawdown (%)", row=2, col=1)
                fig_deep.update_xaxes(title_text="Date", row=2, col=1)

                st.plotly_chart(fig_deep, use_container_width=True)

        with chart_tab3:
            comp_c1, comp_c2 = st.columns(2)
            horizons = [r["Time Horizon"] for r in saved_matrix_results]
            short_labels = [
                h.split(" (")[0].replace("Last ", "").replace(" Years", "Y")
                for h in horizons
            ]
            net_vals = [saved_raw_res[h]["net_final_value_after_tax"] for h in horizons if h in saved_raw_res]
            net_cagrs = [saved_raw_res[h]["cagr_pct"] for h in horizons if h in saved_raw_res]
            gross_cagrs = [saved_raw_res[h]["gross_cagr_pct"] for h in horizons if h in saved_raw_res]

            max_net_val = max(net_vals) if net_vals else 100000.0
            max_cagr_val = max(gross_cagrs + net_cagrs) if (gross_cagrs or net_cagrs) else 50.0

            with comp_c1:
                fig_bar_val = go.Figure()
                fig_bar_val.add_trace(
                    go.Bar(
                        x=short_labels,
                        y=net_vals,
                        name="Net Final Value (₹)",
                        marker_color="#00C853",
                        text=[f"₹{v:,.0f}" for v in net_vals],
                        textposition="outside",
                        cliponaxis=False,
                        textfont=dict(size=12, color="#FFFFFF", family="Arial Black"),
                        hovertemplate="<b>%{x}</b><br>Net Value: ₹%{y:,.2f}<extra></extra>",
                    )
                )
                fig_bar_val.update_layout(
                    template="plotly_dark",
                    title="💰 Net Compounded Wealth by Horizon (₹)",
                    height=460,
                    margin=dict(l=30, r=30, t=65, b=40),
                    yaxis=dict(
                        title="Net Final Value (₹)",
                        range=[0, max_net_val * 1.22],
                        automargin=True,
                    ),
                    xaxis=dict(tickfont=dict(size=12, color="#E2E8F0")),
                )
                st.plotly_chart(fig_bar_val, use_container_width=True)

            with comp_c2:
                fig_bar_cagr = go.Figure()
                fig_bar_cagr.add_trace(
                    go.Bar(
                        x=short_labels,
                        y=gross_cagrs,
                        name="Gross CAGR (%)",
                        marker_color="#2196F3",
                        text=[f"{c:.1f}%" for c in gross_cagrs],
                        textposition="outside",
                        cliponaxis=False,
                        textfont=dict(size=11, color="#90CAF9"),
                        hovertemplate="<b>%{x}</b><br>Gross CAGR: %{y:.2f}%<extra></extra>",
                    )
                )
                fig_bar_cagr.add_trace(
                    go.Bar(
                        x=short_labels,
                        y=net_cagrs,
                        name="Net CAGR Post-Tax (%)",
                        marker_color="#00E676",
                        text=[f"{c:.1f}%" for c in net_cagrs],
                        textposition="outside",
                        cliponaxis=False,
                        textfont=dict(size=11, color="#B9F6CA"),
                        hovertemplate="<b>%{x}</b><br>Net CAGR: %{y:.2f}%<extra></extra>",
                    )
                )
                fig_bar_cagr.update_layout(
                    template="plotly_dark",
                    title="📊 Gross vs Post-Tax Net CAGR (%)",
                    height=460,
                    margin=dict(l=30, r=30, t=65, b=40),
                    barmode="group",
                    yaxis=dict(
                        title="CAGR (%)",
                        range=[0, max_cagr_val * 1.25],
                        automargin=True,
                    ),
                    xaxis=dict(tickfont=dict(size=12, color="#E2E8F0")),
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                )
                st.plotly_chart(fig_bar_cagr, use_container_width=True)


# ==============================================================================
# TAB 4: Custom Backtest Lab
# ==============================================================================
with tab_backtest:
    st.subheader(f"🔍 Historical Simulation Lab: {strategy.name}")

    col1, col2, col3 = st.columns([2, 1, 1])
    with col1:
        selected_symbols = st.multiselect(
            "Select Tickers for Custom Backtest",
            options=StockScreener.get_nifty_500_symbols(),
            default=NIFTY_500_MOMENTUM_GROWTH[:8],
        )
    with col2:
        this_year = datetime.now().year
        year_options = list(range(2000, this_year))
        start_year = st.selectbox("Start Year", year_options, index=year_options.index(this_year - 5))
    with col3:
        bt_capital = st.number_input("Custom Capital (₹)", value=100000.0, step=10000.0)

    if st.button("🚀 Run Custom Backtest", type="primary"):
        if not selected_symbols:
            st.error("Please select at least one ticker.")
        else:
            with st.spinner("Running event-driven simulation with Zerodha charges & capital gains tax..."):
                # Fetch 2 extra years so the 200 EMA / 52-week indicators are warmed up at the start date
                from_dt = datetime(start_year - 2, 1, 1)
                to_dt = datetime.now()
                data_feed = data_mgr.get_multi_decade_batch(selected_symbols, from_dt, to_dt)

                risk_cfg = RiskConfig(initial_capital=bt_capital, max_open_positions=3)
                risk_mgr = RiskManager(risk_cfg, "full_capital")
                backtester = Backtester(
                    strategy=strategy,
                    risk_manager=risk_mgr,
                    initial_capital=bt_capital,
                    equity_stcg_rate=stcg_tax_rate,
                    fno_tax_rate=fno_tax_rate,
                )
                results = backtester.run(data_feed, start_date=datetime(start_year, 1, 1))

            if results:
                st.success("✅ Simulation Complete!")
                m1, m2, m3, m4, m5 = st.columns(5)
                m1.metric("Net Final Value", f"₹{results['net_final_value_after_tax']:,.2f}")
                m2.metric("Net CAGR (Post-Tax)", f"{results['cagr_pct']:.2f}%")
                m3.metric("Max Drawdown", f"{results['max_drawdown_pct']:.2f}%")
                m4.metric("Win Rate", f"{results['win_rate_pct']:.1f}%")
                m5.metric("Profit Factor", f"{results['profit_factor']:.2f}")

                # Equity Curve
                eq_df = results.get("equity_df")
                if eq_df is None or eq_df.empty:
                    eq_list = results.get("equity_curve", [])
                    if eq_list:
                        eq_df = pd.DataFrame(eq_list)
                        if "date" in eq_df.columns:
                            eq_df.set_index("date", inplace=True)

                if eq_df is not None and not eq_df.empty:
                    st.markdown("### 📈 Tax-Adjusted Equity Curve")
                    fig = go.Figure()
                    fig.add_trace(
                        go.Scatter(
                            x=eq_df.index,
                            y=eq_df["portfolio_value"],
                            mode="lines",
                            name="Portfolio Value (₹)",
                            line=dict(color="#00E676", width=2.5),
                            fill="tozeroy",
                            fillcolor="rgba(0, 230, 118, 0.1)",
                        )
                    )
                    fig.update_layout(
                        template="plotly_dark",
                        height=450,
                        margin=dict(l=20, r=20, t=30, b=20),
                        xaxis_title="Date",
                        yaxis_title="Portfolio Value (₹)",
                    )
                    st.plotly_chart(fig, use_container_width=True)

                # Trade Logs
                st.markdown("### 📜 Executed Trade Logs")
                trades = [o for o in backtester.broker.order_history if o.transaction_type in ("SELL", "COVER")]
                if trades:
                    trade_df = pd.DataFrame(
                        [
                            {
                                "Symbol": t.symbol,
                                "Type": t.transaction_type,
                                "Quantity": t.quantity,
                                "Exit Price": f"₹{t.price:,.2f}",
                                "P&L (₹)": f"₹{t.pnl:+,.2f}",
                                "Charges": f"₹{t.charges:,.2f}",
                                "Reason": t.reason,
                                "Timestamp": t.timestamp.strftime("%Y-%m-%d") if isinstance(t.timestamp, (datetime, pd.Timestamp)) else str(t.timestamp),
                            }
                            for t in trades
                        ]
                    )
                    st.dataframe(trade_df, use_container_width=True)


# ==============================================================================
# TAB: Monthly 12-1 Momentum Rotation
# ==============================================================================
with tab_rotation:
    st.subheader("🔁 Monthly 12-1 Momentum Rotation")
    st.markdown(
        "Ranks liquid Nifty 500 stocks by return from 12 months ago to 1 month ago and holds the top N, equal money in each. "
        "Run it **once a month, on the last trading day**. Nothing is needed in between: there are no stop-losses and no daily "
        "monitoring. Stocks that fall out of the top N are sold at the next monthly run and open slots are refilled; stocks that "
        "stay in the top N are left alone."
    )
    with st.expander("Why no stop-loss, and what to expect"):
        st.markdown(
            "- Stops were tested on the point-in-time universe (15–30% below entry, slot kept in cash until the next monthly run). "
            "They lowered returns by about 1–6 points a year and did **not** reliably reduce the worst drawdown, because the big "
            "losses come from the whole market falling at once. So the strategy is run without stops.\n"
            "- The price you accept: expect drawdowns of about 35–45% at some point, and individual stocks can fall a lot between "
            "monthly runs.\n"
            "- Realistic range from the point-in-time backtests: roughly 19–25% a year before tax. Backtests on today's constituents "
            "look much better but are survivorship-biased.\n"
            "- Live orders are real CNC market orders. The rotation only manages positions it bought itself (recorded in "
            "`.rotation_book.json`); your other Zerodha holdings are never sold."
        )

    # ---- 1. Balance & capital -------------------------------------------------
    st.markdown("#### 1️⃣ Balance & capital for this strategy")
    rot_snap, rot_snap_err = None, None
    try:
        rot_snap = agent.rotation_snapshot()
    except Exception as e:
        rot_snap_err = str(e)
    if rot_snap_err:
        st.warning(f"Could not read the {agent.mode} account: {rot_snap_err}")
    held_value = rot_snap["holdings_value"] if rot_snap else 0.0
    spend_cash = rot_snap["cash"] if rot_snap else 0.0
    b1, b2, b3, b4 = st.columns(4)
    b1.metric("Mode", agent.mode.upper())
    b2.metric("Spendable cash", f"₹{spend_cash:,.0f}")
    b3.metric("Rotation holdings", f"₹{held_value:,.0f}", f"{len(rot_snap['holdings']) if rot_snap else 0} stocks", delta_color="off")
    b4.metric("Last monthly run", (rot_snap or {}).get("last_executed") or "—")

    if "rot_budget" not in st.session_state:
        st.session_state["rot_budget"] = float(round(spend_cash + held_value, -2)) or 100000.0
    rot_budget = st.number_input(
        "Capital to use for this strategy (₹)",
        min_value=0.0,
        step=10000.0,
        key="rot_budget",
        help="Total money the rotation may hold: its current stocks plus new buys. It never uses more than your spendable cash.",
    )
    if agent.mode == "paper":
        has_paper_positions = bool(agent.paper_broker.positions)
        if st.button("💾 Set paper balance to this amount", disabled=has_paper_positions):
            agent.set_capital(rot_budget, reset_cash=True)
            st.rerun()
        if has_paper_positions:
            st.caption("The paper balance can only be reset while the paper account has no open positions.")
    elif rot_snap and rot_budget > spend_cash + held_value:
        st.warning("This is more than your spendable cash plus rotation holdings, so only the available cash will be used.")
    else:
        st.caption("In live mode the balance comes from Zerodha; the amount above only limits how much this strategy may use.")

    last_result = st.session_state.get("rotation_result")
    if last_result:
        placed, planned = last_result["placed"], last_result["planned"]
        (st.success if placed == planned else st.warning)(f"Last run: {placed} of {planned} orders placed ({last_result['mode'].upper()}).")
        st.dataframe(pd.DataFrame(last_result["orders"]), use_container_width=True)

    # ---- 2. Scan ----------------------------------------------------------------
    st.markdown("#### 2️⃣ Scan the Nifty 500")
    if st.button("🔍 Scan Nifty 500 for momentum leaders", type="primary"):
        with st.spinner("Ranking the universe on 12-1 momentum..."):
            try:
                new_scan = agent.scan_momentum_universe()
                st.session_state["rotation_scan"] = new_scan
                st.session_state.pop("rotation_result", None)
                st.session_state["rot_n"] = suggest_top_n(list(new_scan["ranked"].index), new_scan["prices"], rot_budget)[0]
                st.rerun()
            except Exception as e:
                st.session_state.pop("rotation_scan", None)
                st.error(f"Scan failed: {e}")

    scan = st.session_state.get("rotation_scan")
    if scan:
        ranked_names = list(scan["ranked"].index)
        st.caption(f"Signal as of the latest completed bar: **{pd.Timestamp(scan['as_of']).date()}** · top {len(ranked_names)} of the liquid Nifty 500 by 12-1 return.")

        # ---- 3. How many stocks ------------------------------------------------
        st.markdown("#### 3️⃣ How many stocks to buy")
        suggested, size_rows = suggest_top_n(ranked_names, scan["prices"], rot_budget)
        sug_row = next(r for r in size_rows if r["n"] == suggested)
        if sug_row["skipped"] == 0 and sug_row["deployed_pct"] >= 90:
            st.info(
                f"Suggested: **{suggested} stocks** (₹{sug_row['slot_value']:,.0f} each). It is the largest number where every pick "
                f"is affordable and {sug_row['deployed_pct']:.0f}% of the capital gets invested. Returns were similar from 5 stocks "
                f"upward in the backtests, but drawdowns were smaller with more stocks."
            )
        else:
            st.warning(
                f"₹{rot_budget:,.0f} is small for these picks: even the best choice ({suggested} stocks) leaves "
                f"{sug_row['skipped']} unaffordable and invests {sug_row['deployed_pct']:.0f}%. Raise the capital for a cleaner fit."
            )
        with st.expander("Affordability by number of stocks"):
            st.dataframe(
                pd.DataFrame(size_rows).rename(
                    columns={"n": "Stocks", "slot_value": "Per stock (₹)", "buys": "Affordable", "skipped": "Unaffordable", "deployed_pct": "Invested %"}
                ).round(1),
                use_container_width=True,
            )
        st.session_state.setdefault("rot_n", suggested)
        rot_n = st.slider("Stocks to hold", 5, 20, key="rot_n")

        # ---- 4. Plan -----------------------------------------------------------
        st.markdown("#### 4️⃣ Orders to place")
        plan = None
        try:
            plan = agent.build_rotation_plan(scan, rot_n, rot_budget)
        except Exception as e:
            st.error(f"Could not build the plan: {e}")
        if plan:
            buy_map = {s: (q, px) for s, q, px in plan["buys"]}
            skip_map = dict(plan["skipped"])
            rows = []
            for n_, (sym, score) in enumerate(plan["ranked"].items()):
                if plan["holdings"].get(sym, 0) > 0:
                    action, qty, cost = "HOLD", plan["holdings"][sym], None
                elif sym in buy_map:
                    action, qty, cost = "BUY", buy_map[sym][0], buy_map[sym][0] * buy_map[sym][1]
                else:
                    action, qty, cost = f"SKIP ({skip_map.get(sym, '')})", 0, None
                rows.append(
                    {
                        "Rank": n_ + 1, "Symbol": sym, "12-1 Return": f"{score * 100:.1f}%",
                        "Last Close (₹)": round(plan["prices"].get(sym, float("nan")), 2),
                        "Action": action, "Qty": qty, "Est. Cost (₹)": None if cost is None else round(cost),
                    }
                )
            st.dataframe(pd.DataFrame(rows), use_container_width=True)
            if plan["sells"]:
                st.markdown("**Sell (dropped out of the top N)**")
                st.dataframe(
                    pd.DataFrame(
                        [{"Symbol": s, "Qty": q, "Last Close (₹)": round(plan["prices"].get(s, 0.0), 2), "Est. Proceeds (₹)": round(q * plan["prices"].get(s, 0.0))} for s, q in plan["sells"]]
                    ),
                    use_container_width=True,
                )
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Sells", len(plan["sells"]))
            m2.metric("Buys", len(plan["buys"]))
            m3.metric("Skipped", len(plan["skipped"]))
            m4.metric("Est. buy cost", f"₹{sum(q * px for _, q, px in plan['buys']):,.0f}")
            st.caption("Quantities use the last close; real fills differ slightly. Sale proceeds are assumed usable for the buys.")

            # ---- 5. Execute ----------------------------------------------------
            st.markdown("#### 5️⃣ Execute")
            n_orders = len(plan["sells"]) + len(plan["buys"])
            if n_orders == 0:
                st.info("Nothing to do: the portfolio already matches the ranking.")
            elif agent.mode == "paper":
                if st.button(f"📝 Execute {n_orders} orders on the paper account"):
                    done = agent.execute_momentum_rotation(plan)
                    st.session_state["rotation_result"] = {"placed": len(done), "planned": n_orders, "orders": done, "mode": "paper"}
                    st.session_state.pop("rotation_scan", None)
                    st.rerun()
            else:
                st.warning(
                    "🟢 **LIVE**: this sends real CNC market orders to Zerodha (sells first, then buys), with no stop-loss. "
                    "Place them during market hours (09:15–15:30 IST). If Zerodha answers 'No IPs configured for this app', register this machine's public IP in the Kite developer console first. Re-run the scan afterwards to confirm the holdings."
                )
                live_ok = st.checkbox("I understand these are real orders on my Zerodha account.", key="rot_live_ok")
                if st.button(f"🚀 Place {n_orders} LIVE orders", disabled=not live_ok):
                    try:
                        done = agent.execute_momentum_rotation(plan, confirm_live=True)
                        st.session_state["rotation_result"] = {"placed": len(done), "planned": n_orders, "orders": done, "mode": "live"}
                        st.session_state.pop("rotation_scan", None)
                        st.rerun()
                    except Exception as e:
                        st.error(f"Live execution failed: {e}")

    st.markdown("---")
    st.markdown("### Backtest")
    bt_c1, bt_c2 = st.columns(2)
    rot_start_year = bt_c1.selectbox(
        "Start Year", list(range(2014, datetime.now().year)), index=list(range(2014, datetime.now().year)).index(datetime.now().year - 5), key="rot_start"
    )
    rot_capital = bt_c2.number_input("Capital (₹)", value=100000.0, step=10000.0, key="rot_cap")
    st.caption(
        "⚠️ Backtests use today's Nifty 500 constituents, so stocks that were later dropped or delisted are missing and "
        "results are optimistic. Tax is approximate (20% of each year's gain)."
    )
    if st.button("🚀 Run Rotation Backtest"):
        with st.spinner("Simulating monthly rotation..."):
            feed = data_mgr.get_multi_decade_batch(
                StockScreener.get_nifty_500_symbols(), datetime(rot_start_year - 2, 1, 1), datetime.now()
            )
            feed = {s: d for s, d in feed.items() if not d.empty}
            res = rotation_backtest(feed, pd.Timestamp(f"{rot_start_year}-01-01"), top_n=st.session_state.get("rot_n", TOP_N), capital=rot_capital)
        if res:
            r1, r2, r3, r4 = st.columns(4)
            r1.metric("CAGR (pre-tax, after costs)", f"{res['cagr_pct']:.1f}%")
            r2.metric("CAGR (approx. after tax)", f"{res['cagr_after_tax_pct']:.1f}%")
            r3.metric("Max Drawdown", f"{res['max_drawdown_pct']:.1f}%")
            r4.metric("Trades", res["trades"])
            fig = go.Figure(go.Scatter(x=res["equity_curve"].index, y=res["equity_curve"].values, mode="lines", line=dict(color="#00E676", width=2.5)))
            fig.update_layout(template="plotly_dark", height=400, margin=dict(l=20, r=20, t=30, b=20), yaxis_title="Portfolio Value (₹)")
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.warning("Not enough data for the selected start year.")


# ==============================================================================
# TAB 6: Championship Guide
# ==============================================================================
with tab_guide:
    st.subheader("📘 Strategy Rules, Charges & Limits")
    st.markdown(
        """
        ### 👑 VCP Breakout (`ChampionshipPatternBreakout`) — as implemented
        Inspired by Mark Minervini's trend template. Long only, daily bars. All must hold on the signal bar:
        1. **Stage 2 trend:** Close > 50 EMA > 200 EMA, and the 200 EMA is higher than 20 bars ago.
        2. **Leadership:** Close within 25% of the 52-week high and at least 30% above the 52-week low.
        3. **Pivot breakout:** Close crosses above the previous 10-day high.
        4. **Contraction:** On the bar before the breakout, 5-day ATR ≤ 0.70 × 20-day ATR.
        5. **Volume dry-up then surge:** prior 5-bar average volume ≤ 0.85 × 50-day average; breakout volume ≥ 1.4 × 50-day average.
        6. **Stop:** 1.8 × 20-day ATR below the signal close. **Exit:** close below the 50 EMA.

        Not implemented: Minervini's RS-rank filter, Qullamaggie's prior 30–100% run and 10/20 EMA trailing exit, shorts.

        ### 🚀 Relative Strength Momentum / 📈 EMA Trend Continuation
        - **Relative Strength Momentum:** Close > 200 EMA, 20 EMA > 50 EMA, 63-bar return > 8%, RSI ≥ 50, close reclaims the 20 EMA. Absolute momentum only (no Nifty comparison). Exit below the 50 EMA.
        - **EMA Trend Continuation:** Close > 200 EMA, 20 EMA > 50 EMA, close crosses above the 20 EMA with RSI in [50, 75]. Stop 1.5 × ATR. Exit below the 50 EMA.
        - **FnO Trend:** 13/34/100 EMA long and short signals on index spot data (^NSEI, ^NSEBANK); the backtest assumes 3× leverage.

        ### 🔁 Monthly Momentum Rotation (own tab)
        Cross-sectional 12-1 momentum, no chart patterns. **Run once a month, on the last trading day; nothing is needed in between.** The tab shows your balance and a capital amount for the strategy, scans the Nifty 500 by return from 12 months ago to 1 month ago (latest month skipped; median daily traded value must exceed ₹5 crore), suggests how many stocks to hold (5–20, the largest count that your capital can fully buy), lists the exact orders, and executes them (paper simulation, or real CNC market orders in live mode after a confirmation tick).
        Names that stay in the top N are left alone, dropped names are sold, open slots are filled. **No stop-losses:** stops of 15–30% were tested and lowered returns without reliably cutting drawdowns. Live mode only manages positions the rotation itself bought (recorded in `.rotation_book.json`); other holdings are never sold.
        Backtests on today's constituents are survivorship-biased. A point-in-time check put the realistic range at roughly 19–25% a year before tax with 35–45% drawdowns (single historical path, delisted losers missing, so treat it as an upper estimate).

        ### ⏱️ How trades are simulated
        - Signals are computed on a bar's close and **filled at the next bar's open** (a gap through the stop skips the entry).
        - After a position gains 10%, an 8% trailing stop is ratcheted up (it never moves down). Live mode mirrors this on a Zerodha GTT.
        - Live scans rank signals by 63-bar return and fill the best first.
        - Data comes from Yahoo Finance daily bars (adjusted), not Kite. The Nifty 500 list is *today's* constituents, so historical results carry survivorship bias.

        ### 🏛️ Zerodha Charges & Indian Equity Tax (modelled)
        - **Delivery:** brokerage ₹0; STT 0.1% on buy and sell; NSE transaction 0.00307%; stamp duty 0.015% on buy; SEBI ₹10/crore; DP ₹15.34 per scrip on sell.
        - **Futures:** brokerage min(₹20, 0.03%) per order; STT 0.05% on sell; NSE transaction 0.00183%. **Options:** ₹20 per order; STT 0.15% on sell premium; NSE transaction 0.03553%.
        - **GST:** 18% on brokerage + transaction charges + SEBI fees.
        - **Equity tax:** per financial year, STCG at the rate set in the sidebar (default 20%) for holdings up to 12 months; LTCG 12.5% above ₹1.25 lakh for longer holds. Short-term losses offset long-term gains within the same year. Cess, surcharge and loss carry-forward are **not** modelled. FnO profits use the flat FnO rate.
        - Backtest results are simulations on historical data and are not a forecast.
        """
    )
