---
name: zerodha-trading-lab
description: Guide for operating, modifying, and monitoring the Zerodha Algo Trading System & Tax-Adjusted Research Lab — covers Kite Connect API authentication, Champion Breakout strategies, Risk Manager with 3-slot capital allocation, cloud GTT trailing stop-losses, incremental delta caching, vectorized backtests, and the Zerodha Trading MCP server. Use whenever working on Zerodha trading bots, backtests, or market execution in this workspace.
---

# Zerodha Algo Trading System & Tax-Adjusted Research Lab

High-alpha algorithmic trading system and research lab built for Zerodha Kite Connect and the Indian stock market (NSE).

## Architecture & Core Modules

1. **Authentication (`src/auth/session.py`)**:
   - 1-Click morning OAuth: user authenticates on Zerodha.com → redirected to `http://127.0.0.1:5000/callback`.
   - Access token cached in `.token_cache.json` for the trading day. No passwords or TOTPs stored on disk.

2. **Strategies (`src/strategies/`)**:
   - `ChampionshipPatternBreakout`: Minervini VCP & Qullamaggie High Tight Flags (Stage 2: `Close > 50 > 200 EMA`, $ATR_5 / ATR_{20} \le 0.70$, 10-day pivot breakout, trailing stops).
   - `EMAMomentumBreakout`: 20/50/200 EMA crossover with RSI momentum.
   - `RelativeStrengthMomentum`: 3M/6M relative strength outperformance vs Nifty 50.
   - `FnODirectionalMomentum`: 2-way Nifty/BankNifty futures/options trend strategy.
   - All strategies implement `generate_signals_vectorized(df, symbol)` for $O(1)$ vectorized numpy evaluation.

3. **Incremental Delta Caching & Data (`src/data/historical.py`)**:
   - Master persistent disk cache: `data_cache/<SYMBOL>_historical.csv`.
   - Concurrent batch fetcher (`get_multi_decade_batch()`, 12 threads) with progress callbacks.
   - Delta sync: downloads historical data once; subsequent runs only fetch missing dates (`cached_max → today`), enabling sub-2-second data loading across 500 stocks.

4. **Vectorized Event-Driven Backtesting (`src/backtest/backtester.py`)**:
   - Pre-indexes signals by timestamp (`signals_by_date`).
   - Slices only active open positions (0–3 stocks) with $O(1)$ price lookups.
   - Evaluates 5 multi-period horizons (5Y, 10Y, 15Y, 20Y, 25Y) across 500 stocks in ~15 seconds (net of all charges & 20% STCG tax).

5. **Risk & Sizing Manager (`src/risk/risk_manager.py`)**:
   - **Capital Split**: 3 concentrated slots (`full_capital` split, ~₹33,333/trade for ₹1L capital).
   - **Circuit Breaker**: Halts entries if daily loss exceeds 2% (₹2,000 on ₹1L).
   - **Sizing Mode**: Cash-and-Carry (CNC) equity delivery with zero margin debt.

6. **Statutory Charges & Tax Engine (`src/execution/charges_calculator.py`)**:
   - Deducts Zerodha brokerage (₹0 CNC / ₹20 FnO), STT, NSE Exchange charges, GST (18%), Stamp duty, SEBI turnover, and CDSL DP charges (₹15.34/exit).
   - Computes net post-tax CAGR with 20% STCG / 30% FnO deductions.

7. **Order Manager & Cloud GTT Trailing (`src/execution/order_manager.py`, `src/execution/runner.py`)**:
   - Dispatches orders to `PaperBroker` or live Kite Connect.
   - Auto-attaches Zerodha Cloud GTT stop-loss trigger on purchase.
   - Dynamically ratchets GTT stop-loss higher on Zerodha's servers (`kite.modify_gtt`) on 10%+ upward moves (8% trailing buffer from peak).

8. **Dynamic Nifty 500 Screener (`src/screener/screener.py`)**:
   - Fetches and caches all 500 official constituents directly from NSE archives (`ind_nifty500list.csv`).

9. **Dashboard & Port Cleaner (`app.py`, `start_dashboard.py`, `src/utils/port_cleaner.py`)**:
   - Streamlit dashboard pinned to `http://localhost:8500`.
   - Automatically cleans occupied ports `8500–8515` and `5000` on startup and exit.

10. **MCP Server (`mcp_server/`, `.bob/mcp.json`)**:
    - Exposes 7 tools: `zerodha_get_login_url`, `zerodha_submit_request_token`, `zerodha_get_portfolio_status`, `zerodha_scan_market_opportunities`, `zerodha_execute_scan_trades`, `zerodha_update_trailing_stops`, `zerodha_emergency_square_off`.

## Daily Operating Routine

1. **Launch**: `./.venv/bin/python3 start_dashboard.py` (opens Streamlit on `http://localhost:8500`).
2. **Morning Auth (9:00–9:15 AM)**: Click 1-Click Login button, authenticate via Zerodha OAuth redirect.
3. **Execute Entries (9:20 AM)**: Click `▶ Run Watchlist Scan & Execute Entries` (or trigger via MCP tools in Bob chat).
   - Ratchets active trailing stop-losses on Zerodha GTT.
   - Scans Nifty 500 and buys top setups into available slots.
4. **Testing**: Run `./.venv/bin/pytest` (23 unit tests).
