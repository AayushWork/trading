---
name: zerodha-trading-lab
description: Guide for operating, modifying, and monitoring the Zerodha Algo Trading System & Tax-Adjusted Research Lab — covers Kite Connect API authentication, Champion Breakout & Momentum strategies, Risk Manager with 3-slot capital allocation, cloud GTT trailing stop-losses, and the Zerodha Trading MCP server. Use whenever working on Zerodha trading bots, backtests, or market execution in this workspace.
---

# Zerodha Algo Trading System & Tax-Adjusted Research Lab

This workspace houses a high-alpha algorithmic trading system and research lab built for Zerodha Kite Connect and the Indian stock market (NSE).

## Architecture Overview

1. **Authentication (`src/auth/session.py`)**:
   - Manages Zerodha Kite Connect v3 sessions.
   - 1-Click morning login: User logs in securely on Zerodha.com, redirected to `http://127.0.0.1:5000/callback`.
   - Access token is cached in `.token_cache.json` for the trading day. No passwords or TOTPs are stored on disk.

2. **Strategies (`src/strategies/`)**:
   - `ChampionshipPatternBreakout`: US Investing Champions playbook (Mark Minervini VCP / Kristjan Qullamaggie High Tight Flags). Filters Stage 2 uptrends (`Price > 20 EMA > 50 EMA > 200 EMA`), volatility contraction ($ATR_5 / ATR_{20} \le 1.15$), and volume dry-ups.
   - `EMAMomentumBreakout`: 20/50/200 EMA alignment trend following.
   - `RelativeStrengthMomentum`: Relative strength vs Nifty 50.
   - `FnODirectionalMomentum`: 2-way Nifty/BankNifty futures/options trend strategy.

3. **Risk & Sizing Manager (`src/risk/risk_manager.py`)**:
   - **Capital Split**: 3 open positions max (e.g., ~₹33,333 per stock for ₹1 Lakh initial capital).
   - **Circuit Breaker**: Halts new entries if daily loss exceeds 2% (₹2,000 on ₹1 Lakh).
   - **Zero Leverage / Margin**: Strictly Cash-and-Carry (CNC) equity delivery.

4. **Tax & Charges Calculator (`src/execution/charges_calculator.py`)**:
   - Calculates exact Indian statutory charges (STT, GST 18%, Exchange turnover, SEBI charges, Stamp duty, CDSL DP charges ₹15.34).
   - Calculates net post-tax CAGR deducting 20% STCG on equity and 30% on FnO profits.

5. **Order Manager & Runner (`src/execution/order_manager.py`, `src/execution/runner.py`)**:
   - Dispatches orders to `PaperBroker` or live Kite Connect.
   - **Automated GTT Stop-Loss**: Places cloud GTT stop-loss trigger on Zerodha exchange servers immediately upon buying.
   - **Trailing Stop-Loss**: Dynamically updates GTT trigger price higher via `kite.modify_gtt` when stocks move up >10% (8% trailing buffer from peak).

6. **Dynamic Nifty 500 Screener (`src/screener/screener.py`)**:
   - Dynamically fetches official Nifty 500 index constituents from NSE (`ind_nifty500list.csv`).
   - Caches data in `data_cache/` for sub-second repeat queries.

7. **Dashboard & Port Cleaner (`app.py`, `start_dashboard.py`, `src/utils/port_cleaner.py`)**:
   - Streamlit dashboard at `http://localhost:8506`.
   - Automatically terminates stale processes on ports `8500–8510` and `5000` on startup and shutdown.

8. **MCP Server (`mcp_server/`)**:
   - Registered in `.bob/mcp.json`.
   - Exposes tools: `zerodha_get_login_url`, `zerodha_submit_request_token`, `zerodha_get_portfolio_status`, `zerodha_scan_market_opportunities`, `zerodha_execute_scan_trades`, `zerodha_update_trailing_stops`, `zerodha_emergency_square_off`.

## Daily Operating Procedure

1. **Start Dashboard**: `python start_dashboard.py` (opens `http://localhost:8506`).
2. **Morning Auth (9:00 - 9:15 AM)**: Click 1-Click Login button, authenticate on Zerodha portal.
3. **Execute Entries (9:20 AM)**: Click `▶ Run Watchlist Scan & Execute Entries` (or ask Bob in chat).
   - Automatically ratchets existing trailing stop-losses.
   - Scans Nifty 500 and buys top setups into available slots.
4. **End of Day**: Stop-losses remain active on Zerodha cloud GTT servers.
