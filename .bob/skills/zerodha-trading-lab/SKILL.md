---
name: zerodha-trading-lab
description: Operate, modify, test and debug the Zerodha (Kite Connect) algo-trading workspace — Streamlit dashboard, NSE daily-bar strategies (VCP breakout, relative-strength pullback, EMA momentum), monthly 12-1 momentum rotation, backtester with Indian charges and tax, paper/live order execution with GTT stops, Yahoo data cache, and the zerodha-trading MCP server. Use for any work on trading bots, backtests, scans, cache repair or order execution in this workspace.
---

# Zerodha Trading Lab

Python 3.9 project. Daily bars only, NSE equities, long-only (the FnO strategy can short in backtests). Everything runs from the workspace root with `.venv/bin/python`.

## Safety rules
- Live mode places real orders with real money. Never place orders, call live-mode UI actions, or run `emergency_square_off` in live mode as part of a check or test. Use paper mode or fakes (`tests/fakes.py`).
- Never print or commit `.env` or `.token_cache.json`; never write credentials into files or chat.
- A dashboard may already be running on port 8500. Do not kill it. Restarting is the user's call (new code only loads after a restart).
- When running `streamlit.testing.v1.AppTest` in-process, first set `src.utils.port_cleaner._exit_cleanup_registered = True` and use `PYTHONPATH=.`. The app calls `agent.initialize_auth()` on every rerun, which replaces any fake Kite client with the real cached session; to test live-mode UI with `FakeKite`, patch `agent.initialize_auth` and assert `agent.kite_client is fake` before clicking anything.

## Layout
| Path | Role |
|---|---|
| `app.py` | Streamlit dashboard (tabs: Trading Terminal, Live Setup Screener, Multi-Period Horizon Matrix, Custom Backtest Lab, Momentum Rotation, Guide). The sidebar strategy defaults to Relative Strength |
| `main.py` | CLI: `--auth`, `--mode paper\|live\|backtest`, `--days N`. The `paper`/`live` loop uses `EMAMomentumBreakout` on the `config/settings.yaml` watchlist, not the dashboard's selected strategy |
| `start_dashboard.py` | Starts Streamlit on 8500 after freeing the project's own stale listener |
| `config/config.py`, `config/settings.yaml` | Config; env vars below |
| `src/auth/session.py` | `KiteAuthManager`: login URL, request_token exchange, token cached in `.token_cache.json` (valid for the day), callback listener on 127.0.0.1:5000 |
| `src/data/historical.py` | `HistoricalDataManager`: Yahoo Finance daily data + disk cache |
| `src/strategies/` | `pattern_breakout.py` (VCP; the `AutonomousTradingAgent` constructor default), `relative_strength.py`, `ema_momentum.py`, `fno_momentum.py`, `adaptive_meta.py`, `momentum_rotation.py` (pure functions), `sepa.py` (research building blocks), `base.py` |
| `src/screener/screener.py` | `StockScreener.scan_universe` (table) and `scan_and_generate_signals` (BUY signals ranked by 63-bar return) |
| `src/risk/risk_manager.py` | Slot sizing, daily-loss circuit breaker, `compute_trailing_stop` |
| `src/execution/` | `paper_broker.py`, `order_manager.py` (paper/live dispatch, GTT), `runner.py` (`AutonomousTradingAgent`), `rotation_book.py`, `charges_calculator.py` |
| `src/backtest/` | `backtester.py` (event-driven, per-stock strategies), `rotation_backtest.py` (monthly rotation), `sepa_backtest.py` (research) |
| `src/utils/port_cleaner.py` | Port constants (dashboard 8500, callback 5000) and safe stale-process cleanup |
| `scripts/verify_cache.py` | Audits and repairs `data_cache/` against fresh Yahoo data |
| `mcp_server/` | TypeScript MCP server; build with `npm run build` in that folder |
| `tests/` | pytest suite; `tests/fakes.py` has `FakeKite` and `RecordingNotifier` |

## Environment variables
`KITE_API_KEY`, `KITE_API_SECRET` (required for Kite), `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (optional alerts), `TRADING_MODE` (overrides `mode` in settings.yaml). `KITE_USER_ID`, `KITE_PASSWORD`, `KITE_TOTP_SECRET` are loaded into config but nothing logs in with them; login is the manual request_token flow. Set the Kite app's redirect URL to `http://127.0.0.1:5000/callback`.

## Data
- Source is Yahoo Finance (`<SYMBOL>.NS`, indices like `^NSEI`), split/dividend adjusted. Kite is used only for orders, holdings, margins.
- The only cache is `data_cache/<SYMBOL>_historical.csv`. Legacy `*_yf_<start>_<end>.csv` files are ignored (they once truncated and corrupted caches).
- On read: if the cache starts later than requested, older history is fetched once per symbol per day (and rejected if prices disagree); if it lacks the latest session, a delta is fetched once per symbol per day; deltas whose prices do not match the cache are discarded (`delta_is_consistent`). Today's bar is dropped until 15:45 IST.
- A failed download returns an empty frame. There is no synthetic fallback; `generate_mock_ohlcv` is for tests only.
- `yf.Ticker(...).history` is used, not `yf.download` (the latter returned other tickers' prices under threads).
- Repair a suspect cache: `.venv/bin/python scripts/verify_cache.py --dry-run` to audit, without `--dry-run` to replace files that differ from fresh data by more than `--tolerance` (default 0.03) or are missing sessions. Takes a long time for 500 symbols; run it in the background.
- Universe: `StockScreener.get_nifty_500_symbols()` (NSE constituents CSV, cached; falls back to `DEFAULT_UNIVERSE`). It lists today's constituents, so backtests over it have survivorship bias.

## Strategies
- **ChampionshipPatternBreakout (VCP)**: all of — close > EMA50 > EMA200 with EMA200 rising over 20 bars; within 25% of the 52-week high and 30% above the 52-week low; close crosses above the prior 10-day high; ATR5/ATR20 on the prior bar ≤ 0.70; mean volume of the prior 5 bars ≤ 0.85× the 50-day average; breakout volume ≥ 1.4× average. Stop = close − 1.8×ATR20, no target. Exit (SELL) when close falls below EMA50. Not implemented: RS-rank, prior-run filter, short side. Thresholds are in `params`.
- **RelativeStrengthMomentum**: close > EMA200, EMA20 > EMA50, 63-bar return > `momentum_threshold` % (default 8.0), RSI ≥ 50, close reclaims EMA20; stop 2×ATR; exit below EMA50. It is an absolute-return filter, not a ranking against Nifty.
- **EMAMomentumBreakout**: EMA-trend breakout; docstring lists the exact rules.
- **FnODirectionalMomentum**: index/futures momentum (EMA 13/34); treated as FnO by the backtester (3× leverage, FnO charges, 30% flat tax).
- **AdaptiveChampionEngine**: RS signal if present, else VCP. It does not gate by regime; `classify_market_sentiment(index_df)` is an informational 0–100 index-trend score and returns regime UNKNOWN / score `None` when there are fewer than 50 bars.
- Strategies must implement `calculate_indicators`, `generate_signal`, and (for speed) `generate_signals_vectorized`; the single-bar and vectorized paths must agree (tested for VCP).

## Momentum rotation (`momentum_rotation.py`, `rotation_backtest.py`, agent methods, dashboard tab)
- Rule: on the last trading day of the month rank symbols by `close[t-21] / close[t-252] - 1`; eligible = price on that day, full window, median 60-day traded value ≥ ₹5 crore (and, in backtests, a member of the index on that date when `membership` is given). Hold the top 20, slot value = equity / 20. Held names still in the top 20 are untouched; dropped names are sold; open slots are bought in rank order with whole shares and available cash. No stops; exit is by rank only.
- Backtest: signal on month-end close, fills at the next open, 0.17% per side cost, approximate tax (20% of each calendar year's positive gain, no carry-forward). Without `membership` the universe is today's constituents (survivorship-biased).
- Agent: `scan_momentum_universe()` ranks (top 30 + all last closes); `build_rotation_plan(scan, top_n, budget)` turns a scan into sells/buys; `plan_momentum_rotation` does both. `budget` caps the money the rotation may hold (its stocks + spendable cash). `suggest_top_n` (module function) picks the largest N in 5–20 whose picks are all affordable with ≥90% invested; the sweep showed similar returns from 5 stocks up and smaller drawdowns with more, 3 stocks was far worse.
- Which positions are "the rotation's": paper = positions with `trailing_enabled=False`; live = symbols in `.rotation_book.json` (git-ignored; written by `rotation_book.py`) that Kite still holds. Other holdings are never planned or sold. Spendable live cash = 99% of Kite equity `net` margin.
- `execute_momentum_rotation(plan, confirm_live=False)`: paper simulates fills at the plan prices; live needs `confirm_live=True` and an authenticated session, cancels GTTs on sells, sells first, then buys with CNC market orders via `OrderManager.place_market_order` (no stop). Failed orders are not recorded in the book, so re-running the plan retries them. Sale proceeds being usable for same-day buys is assumed, not verified.
- Run once a month on the last trading day; nothing in between. Stops (15–30% below entry, slot kept in cash) were tested on the point-in-time universe and cut returns by ~1–6 points a year without reliably reducing max drawdown, so none are used.
- Kite's order API rejects orders with "No IPs configured for this app" until the machine's public IP is whitelisted in the Kite developer console (Profile -> IP Whitelist, max two IPs, changeable once a week; required since 1 April 2026 for all API order placement; read-only APIs and the market-data stream are exempt). A home broadband static IP costs about Rs 350/month (Airtel), which is ~4% a year on a Rs 1 lakh account. Orders typed by hand in the Kite app/web are not API orders and need no whitelisting, so the tab's order table can be executed manually.
- Order cadence at Rs 1 lakh (point-in-time backtests, 2018-2026): rotation = one day a month, about 7 orders (N=10) to 13 (N=20), DP charges of ~Rs 16 per scrip sold cost roughly 0.7-1.2 points a year; SEPA trailing-stop variant = ~9-12 entries and as many exits a year, orders in only 20-40% of weeks, positions held ~70-100 days with a standing GTT stop that is raised by hand; SEPA with the 50-day exit = ~20 round trips a year.
- Point-in-time check (membership history from the CC0 dataset `aditya-jha/nse-historical-membership`; 121 delisted names had no prices): about 19–25% a year before tax, 35–45% max drawdown, across start years 2018/2021/2023 and two rebalancing implementations. Biased (today's constituents) runs showed 33–59%. A single path; treat as research.

## Minervini-style research (no leverage; results on the point-in-time Nifty 500, same 0.17% cost model)
Code (not wired into the dashboard): `src/strategies/sepa.py` (trend template, RS rank, 3-window contraction base + volume breakout, index regime), `src/backtest/sepa_backtest.py` (daily sim: risk-% sizing, 7% stop, gap-aware stop fills, optional trailing stop, max positions, 25% position cap, cash only), `rotation_backtest(..., eligible=, regime=)`. Tests: `tests/test_sepa.py`. Fundamentals (EPS/sales growth) are NOT implemented (no data source). The research scripts are saved in `scripts/research/` (they read `/tmp/study/membership.csv` from the CC0 `aditya-jha/nse-historical-membership` dataset and `/tmp/study/pitcache/` Yahoo prices for ex-members, built by `fetch_pit.py`; `/tmp` may be wiped, so re-download first). `sepa_backtest` also takes `leverage` and `interest_per_day`; broker forced liquidation is not modelled.
Pre-declared parameters (Minervini defaults): RS rank >= 70, stop 7%, risk 1.25% of equity per trade, 6 positions, regime = Nifty close > 50-day > 200-day (on only ~47% of days since 2018), exits = stop, break-even after +15%, close below the 50-day average.

CAGR before tax (start 2018 / 2021 / 2023) and worst drawdown:
| System | CAGR | Max drawdown |
|---|---|---|
| Nifty 50 price | 10 / 10 / 9% | -38 / -17 / -16% |
| Rotation N=10 | 24 / 29 / 26% | -50 / -45 / -42% |
| Rotation N=20 | 23 / 32 / 25% | -46 / -37 / -38% |
| Rotation N=20 + trend-template filter | 15 / 24 / 16% | -50 / -46 / -46% |
| Rotation N=20 + regime filter (cash when off) | 8 / 11 / 9% | -27 / -27 / -27% |
| Rotation N=20 + both | 7 / 10 / 8% | -29 / -27 / -27% |
| SEPA strict, pre-declared exits | -4 / -3 / 1% | -37 / -29 / -29% (win rate ~24%) |
| SEPA strict, 25% trailing stop instead of 50-day exit (chosen after seeing results) | 15 / 24 / 31% | -27 / -18 / -19% (win rate ~16-22%) |
Findings: the technical SEPA system without fundamentals or discretion did not beat plain rotation; the 50-day-average exit cut winners early (avg win ~13%); the trailing-exit variant looks good in-sample but out-of-sample 2014-2017 (never used in design, weaker membership coverage) it returned 5% with the regime filter and 15% without, vs Nifty 14% and rotation 30-33%; about 80% of its gross gains came from 5 trades (INDHOTEL, NCC, OFSS, CDSL, FACT). Regime and trend-template filters on the rotation lowered returns more than they lowered drawdowns. Multiple variants were tried, so the in-sample numbers of the best variant are optimistic.
Leverage (25% trailing exit + regime, Rs 6.5 lakh, risk and position cap scaled with leverage, 0.04%/day interest, no forced liquidation) CAGR for starts 2014 (out of sample) / 2018 / 2021 / 2023: 1x 4.9/14.6/24.1/30.8%; 1.5x 4.9/17.4/29.5/39.3%; 2x 3.3/18.7/33.4/46.7%; 3x -2.6/16.9/36.7/59.5%; worst drawdown at 2x -34 to -55%, at 3x -46 to -75%. The "50-60%" appears only at 3x in the 2023-2026 window, when the unlevered system already made 31%. With the pre-declared exits leverage made losses worse (2x: about -11% a year from 2018/2021). Leverage amplifies whatever edge exists; this edge is unproven. MTF terms (Zerodha): up to 5x on ~1,500 eligible stocks, 0.04%/day (~14.6%/yr) on the borrowed part, forced square-off on margin shortfall, losses can exceed deposits on a gap. Not built: MTF product orders, margin monitoring.
Without leverage none of the tested variants approached 50%.

## Other strategies researched (Dec 2026)
- Ranking-rule test inside the rotation (`scripts/research/ranking_variants.py`, point-in-time, N=20, CAGR for starts 2018/2021/2023, max drawdown): current 12-1 = 22.5/31.6/24.9%, -46/-37/-38%; 12-1 divided by 1-year volatility = 25.7/33.5/24.3%, -39/-33/-33% (about the same return, slightly smaller drawdown; within noise, not adopted); 6-1 = 19.5/24.3/17.2%; 3-1 = 8/17/11%; 52-week-high proximity = 12/15/12%; 12-1 only within 15% of the 52-week high = 23/34/24% (no gain); blends of ranks were worse. The 12-1 rule stays.
- Trailing stops and weekly rebalancing in the rotation (`scripts/research/stops_weekly.py`, point-in-time, N=20, CAGR for starts 2018/2021/2023; baseline 22/31/24%, drawdown -46/-37/-38%): trailing stop 10% below the highest close, cash waits for month-end = 8/10/3%; same with the freed slot refilled by the next-ranked name = 12/15/13%, drawdown -37%; 15% trail + refill = 18/23/18%; 20% = 17/24/19%, drawdown -43%. A 10% stop is hit about 250 times a year with 20 slots and turnover rises from 7x to 32x equity a year (costs about 5 points a year); N=10 behaved the same way. Weekly rebalancing without stops = 22/30/20% at N=20 and 29/31/21% at N=10 with double the turnover and larger drawdowns: no reliable gain. Stops and weekly rebalancing are not used. Running trailing stops would also need daily GTT updates, which need the static-IP whitelist.
- Published long-run evidence: NSE Nifty200 Momentum 30 about 18-19% a year vs Nifty 50 about 13.6% since 2005 (partly back-calculated), 2008 drawdown about -70%, 5+ year recoveries; one independent test found the edge sits in low-turnover (less liquid) names.
- F&O: SEBI FY25 study, 91% of individual F&O traders lost money (average about Rs 1.1 lakh). Nifty lot is 65 (about Rs 15 lakh notional) so one lot needs Rs 1.5-2 lakh margin for hedged selling; defined-risk condor/spread backtests are marginal after costs and mostly came from one period. Not built, not recommended with Rs 1-7 lakh; only bought options or hedged spreads cap loss at the premium/spread width.
- Post-earnings drift: positive on NSE in several studies (about +0.6 to +3% vs index over 40-63 days on average, mostly from a few large surprises); needs an earnings data source that the project does not have.

## Current status and user context (update when it changes)
- Goal: high-risk/high-reward growth by copying Minervini-style rules mechanically, without owing more than the capital (so cash delivery only). Capital under consideration: Rs 1 lakh as test money, possibly Rs 6-7 lakh later. Leverage was discussed and NOT recommended as a starting point (at most 1.5x, only after a proven unlevered live period).
- Evidence-based position: the plain monthly rotation (about 19-25% a year before tax, 35-50% drawdowns, realistic) tested better than the Minervini-style technical system (0-15% realistic, 5-35% worst drawdowns, depends on a few big winners); fundamentals and discretion are the untested part of his method.
- Suggested path: paper trade 2-3 months, then live with Rs 1 lakh unlevered, then add capital in tranches. Live rotation orders from the dashboard need the static-IP whitelist; the user declined the Rs 350/month static IP for now and can place the tab's orders by hand in Kite.
- Offered but not built: a semi-manual weekly SEPA candidate list (buy price, 7% stop, position size) in the dashboard; MTF order support.
- Never place live orders in tests. A previous test run accidentally sent three real buy requests through the real cached session (all rejected by Zerodha for the missing IP); see the AppTest rule above.

## Backtester (`Backtester.run(data_feed, start_date=None)`)
- A signal on a bar's close fills at the **next bar's open**; a BUY whose open is at/below the stop is skipped; signals on the last bar never trade.
- `start_date` warms indicators up on earlier history but only trades from that date.
- Slippage 0.05% per side by default; open positions are liquidated at the final close.
- Position size = slot capital (`equity / max_open_positions`, capped by cash), compounding.
- Stops/trailing: the paper broker checks the close; fills happen at that close (no intrabar stop fill).
- Win rate and profit factor are net of charges. Equity tax uses `calculate_equity_tax` per financial year: STCG 20%, LTCG 12.5% above ₹1.25 lakh exemption for holds > 365 days, short-term loss offsets long-term gain. No cess, no loss carry-forward. FnO is a flat 30% of net profit.
- Limits: daily bars only, survivorship bias, no liquidity/impact model, no corporate-action handling beyond Yahoo's adjustment.

## Charges (`IndianMarketChargesCalculator`)
Zerodha equity delivery has zero brokerage; the calculator adds STT, exchange transaction charges, SEBI fees, stamp duty, DP charges and GST at the rates coded in `charges_calculator.py` (check that file for current values; rates change). Intraday/futures pay the lower of 0.03% or ₹20 per order; options pay ₹20 per order.

## Execution
- **Paper** (`PaperBroker`): in memory only, fills at price ± slippage, rejects duplicate buys, scales quantity to cash, charges applied on sell, trailing stop starts at +10% gain and sits 8% below price (never lowered), target exits supported.
- **Live** (`OrderManager`, mode `live`): market CNC orders via Kite. Owned shares = `kite.holdings()` (quantity + `t1_quantity`) merged with `kite.positions()["net"]`, no double count; slot counts use this merged set, so overnight holdings occupy slots. A buy is skipped if the symbol is held, the account state can't be read, or the quantity is 0.
- After a live BUY a single-leg cloud GTT stop (limit 0.5% under trigger) is placed; if that fails an "UNPROTECTED POSITION" alert is sent.
- Trailing stop: `update_positions_and_stops` raises the GTT with `modify_gtt(trigger_type=...)` only when +10% above average price, to 8% below last price, never lower than the existing trigger and always below the last price.
- Live SELL sells the held quantity after deleting that symbol's active GTTs. `emergency_square_off_all` does this for every holding and counts only successful orders; it returns 0 if unauthenticated.
- Circuit breaker: `refresh_circuit_breaker` feeds realised + unrealised day P&L (Kite positions in live, today's paper sells in paper) to `RiskManager`; entries are blocked once the loss reaches `max_daily_loss_percent` (default 2%).
- Kite holdings/positions field semantics are assumed from the Kite API docs and are tested only against `FakeKite`, never against the real account.

## Dashboard
Run `.venv/bin/python start_dashboard.py` (port 8500). The Kite login redirect is received by a listener on port 5000 started once per session. The Nifty trend banner uses real `^NSEI` data and shows UNKNOWN when it is unavailable. Positions, slots and sizing come from `agent.get_position_rows()` in both modes. Backtest tabs use the same `Backtester` and `start_date` warm-up.

## MCP server (`zerodha-trading`)
Tools: `zerodha_get_login_url`, `zerodha_submit_request_token`, `zerodha_get_portfolio_status`, `zerodha_scan_market_opportunities`, `zerodha_execute_scan_trades`, `zerodha_update_trailing_stops`, `zerodha_emergency_square_off`. Each call runs a fresh Python process; mode, capital and max positions go via argv. Live mode requires a valid cached Kite session or aborts. Paper state does not persist between calls. `update_trailing_stops` and `emergency_square_off` default to **live**. After editing `mcp_server/src/index.ts` run `npm run build` there.

## Tests
`.venv/bin/python -m pytest -q` (offline: no network, no Kite). Network and Telegram are replaced by monkeypatched `_download_yf_range`, `FakeKite` and `RecordingNotifier`. When fixing a bug, add a regression test next to the existing ones (`test_order_manager_live.py`, `test_runner.py`, `test_historical.py`, `test_backtester_execution.py`, `test_vcp.py`, `test_screener.py`, `test_momentum_rotation.py`, `test_sepa.py`, ...).

## Known limitations
- No intraday/streaming trading; `src/data/stream.py` is not used by the dashboard.
- Paper account is not persisted across restarts.
- Real-money behaviour of GTT and holdings handling has not been exercised against a live account by the tests.
- Backtest results depend on Yahoo's adjusted data and today's index constituents; treat them as research, not expectations.
