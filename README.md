# Zerodha Kite Connect Algorithmic Trading System

A modular, production-ready, fully automated trading platform built in Python for Indian financial markets (NSE/BSE) using the **Zerodha Kite Connect API**.

Designed for complete portability, risk-first execution, and seamless operation on any local machine, cloud VM (AWS/GCP/DigitalOcean), or Docker container.

---

## 🏗 Architecture Overview

```mermaid
flowchart TD
    subgraph MarketData [Data & Market Feed]
        A1[Yahoo Finance daily bars, cached in data_cache/] --> B[Data Ingestion Engine]
        A2[Zerodha Kite API: orders, holdings, GTT] --> G
    end

    subgraph StrategyAndSignals [Strategy Layer]
        B --> C[EMA Momentum & Breakout Strategy]
        C --> D[Trade Signal Generator]
    end

    subgraph RiskManagement [Risk & Safety Controls]
        D --> E[Risk Manager]
        E -->|1% Max Risk Sizing| F{Risk Validation}
        E -->|Circuit Breaker Check| F
        E -->|Max Open Positions Check| F
    end

    subgraph OrderRouting [Execution Engine]
        F -->|Passed| G[Order Manager]
        G -->|Mode: Paper| H[Paper Broker Ledger & Slippage Model]
        G -->|Mode: Live| I[Zerodha Kite Connect API]
    end

    subgraph AlertsLogging [Observability]
        G --> J[Telegram / Console Alerts]
        H --> K[Daily P&L & Logs]
        I --> K
    end
```

---

## ✨ Features

- **Dual-Mode Execution:**
  - **Paper Trading Mode:** Simulated trading with realistic slippage, virtual cash balances, dynamic stop-loss/target triggers, and trade logs.
  - **Live Trading Mode:** Direct execution of CNC/MIS market and limit orders via Zerodha Kite Connect.
- **Strict Mathematical Risk Engine:**
  - **1% Rule:** Fixed fractional risk per trade based on distance to stop-loss.
  - **Daily Circuit Breaker (Kill Switch):** Stops trading if total daily drawdown reaches the threshold (e.g., 2% of capital).
  - **Capital Allocation Cap:** Limits max capital deployed per stock (e.g., 25% max).
  - **Reward-to-Risk Validation:** Rejects trades with R:R ratio lower than target (e.g., min 1:2).
- **Core Strategy Framework:**
  - Pluggable strategy interface. Strategies: `ChampionshipPatternBreakout` (VCP breakout), `RelativeStrengthMomentum`, `EMAMomentumBreakout` (20/50/200 EMA, RSI, ATR stop), `FnODirectionalMomentum` (index futures, long/short). See the in-app Guide tab for exact rules.
- **Monthly Momentum Rotation (dashboard tab):**
  - Ranks the Nifty 500 by 12-1 month return and holds the top N (5–20, suggested from your capital), with no stops. Run it once a month on the last trading day. The tab shows your balance, lets you set the capital for the strategy, lists the orders and executes them: paper simulation, or real CNC market orders in live mode after an explicit confirmation (only the positions the rotation bought itself are ever sold; they are recorded in `.rotation_book.json`). A point-in-time backtest suggests roughly 19–25% a year before tax with 35–45% drawdowns; runs on today's constituents are survivorship-biased and look much better.
- **Event-Driven Backtester:**
  - Signals fill at the next bar's open. Results are net of Zerodha charges and per-financial-year STCG/LTCG tax; metrics: Win Rate, Profit Factor, CAGR, Max Drawdown, Sharpe.
- **Observability & Alerts:**
  - Rotating structured file logs (`logs/trading.log`).
  - Telegram webhook notifications for instant order placement, stop-loss hits, and daily summaries.
- **Portability & Docker Ready:**
  - Complete `Dockerfile` and `docker-compose.yml` to deploy anywhere in seconds.

---

## 🚀 Quick Start Guide

### 1. Clone the Repository
```bash
git clone https://github.com/AayushWork/trading.git
cd trading
```

### 2. Set Up Virtual Environment & Dependencies
```bash
python3 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Configure Credentials & Settings
Copy the template configuration:
```bash
cp .env.example .env
```
Edit `.env` and fill in your Kite Connect API credentials:
```ini
KITE_API_KEY=your_api_key_here
KITE_API_SECRET=your_api_secret_here

# Optional: paper (default) or live
TRADING_MODE=paper

# (Optional) Telegram Notifications
TELEGRAM_BOT_TOKEN=your_bot_token
TELEGRAM_CHAT_ID=your_chat_id
```

Customize trading watchlist, risk limits, and strategy parameters in [`config/settings.yaml`](config/settings.yaml).

---

## 📖 Usage

### 1. Launch the Local Web Dashboard (Recommended)
Launch the interactive web UI for multi-decade backtesting, candlestick charts, and live stock screening (runs directly on your local machine):
```bash
streamlit run app.py
```
*Opens automatically in your browser at `http://localhost:8500`.*

### 2. Run Interactive Authentication (For Live Mode)
Zerodha access tokens are valid for one trading day. To authenticate and cache your daily token:
```bash
python main.py --auth
```

### 2. Run Historical Backtest
Evaluate strategy performance on historical data across your watchlist:
```bash
python main.py --mode backtest --days 180
```

### 3. Run in Paper Trading Mode (Simulation)
Test order execution, signal generation, and risk sizing without risking real money:
```bash
python main.py --mode paper
```

### 4. Run in Live Mode
Execute real trades through your Zerodha account:
```bash
python main.py --mode live
```

---

## 🐳 Running with Docker

Run the trading bot in a detached container:
```bash
docker compose up -d --build
```
View live logs:
```bash
docker compose logs -f
```

---

## 🧪 Running Tests

Run the comprehensive unit test suite:
```bash
pytest -v
```

---

## 📂 Project Structure

```
trading/
├── .env.example              # Environment variables template
├── .gitignore                # Git ignore rules (protects credentials and tokens)
├── Dockerfile                # Container definition
├── docker-compose.yml        # Docker compose setup
├── requirements.txt          # Python dependencies
├── README.md                 # Project documentation
├── config/
│   ├── config.py             # Configuration loader & dataclasses
│   └── settings.yaml         # Strategy, risk, and watchlist parameters
├── src/
│   ├── auth/                 # Kite Connect session & token caching
│   ├── data/                 # Historical data fetcher & KiteTicker stream
│   ├── risk/                 # Risk Manager & position sizing engine
│   ├── strategies/           # BaseStrategy & strategy implementations
│   ├── execution/            # PaperBroker & OrderManager
│   ├── backtest/             # Event-driven backtesting engine
│   └── utils/                # Structured logger & Telegram notifier
├── tests/                    # Unit and integration test suite
└── main.py                   # Main CLI entry point
```

---

## ⚠️ Disclaimer
*This software is for educational and automated execution purposes. Financial markets carry risk. Always backtest and paper trade thoroughly before deploying real capital.*
