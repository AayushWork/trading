import argparse
import sys
import time
from datetime import datetime, timedelta
from typing import Dict, List

import pandas as pd

from config.config import config
from src.auth.session import KiteAuthManager
from src.data.historical import HistoricalDataManager
from src.data.stream import MarketDataStreamer
from src.risk.risk_manager import RiskManager
from src.strategies.ema_momentum import EMAMomentumBreakout
from src.execution.paper_broker import PaperBroker
from src.execution.order_manager import OrderManager
from src.backtest.backtester import Backtester
from src.utils.logger import get_logger
from src.utils.notifier import Notifier

logger = get_logger("main", log_level=config.log_level)


def handle_auth():
    """Handles Kite Connect authentication workflow."""
    print("=" * 60)
    print("ZERODHA KITE CONNECT AUTHENTICATION")
    print("=" * 60)
    if not config.credentials.api_key or not config.credentials.api_secret:
        print("ERROR: KITE_API_KEY and KITE_API_SECRET must be configured in .env")
        return

    auth_mgr = KiteAuthManager(
        api_key=config.credentials.api_key,
        api_secret=config.credentials.api_secret,
    )
    login_url = auth_mgr.get_login_url()
    print(f"\n1. Open this URL in your browser to log in:\n\n{login_url}\n")
    print("2. After successful login, you will be redirected to your registered callback URL.")
    print("3. Copy the 'request_token' parameter from the redirected URL.")
    req_token = input("\nEnter the request_token: ").strip()

    if req_token:
        try:
            token = auth_mgr.generate_session_from_request_token(req_token)
            print(f"\n[SUCCESS] Access token generated and cached successfully for today!")
        except Exception as e:
            print(f"\n[ERROR] Authentication failed: {e}")


def run_backtest(days: int = 180):
    """Executes a backtest on watchlist instruments."""
    print("=" * 60)
    print(f"RUNNING HISTORICAL BACKTEST ({days} DAYS)")
    print(f"Strategy: {config.strategy.name} | Initial Capital: ₹{config.risk.initial_capital:,.2f}")
    print("=" * 60)

    # Prepare Historical Data
    to_date = datetime.now()
    from_date = to_date - timedelta(days=days)
    data_mgr = HistoricalDataManager(kite_client=None)

    data_feed: Dict[str, pd.DataFrame] = {}
    for inst in config.watchlist:
        df = data_mgr.get_historical_candles(
            symbol=inst.symbol,
            instrument_token=inst.token or 0,
            from_date=from_date,
            to_date=to_date,
            interval=config.market.timeframe,
            use_cache=True,
        )
        if not df.empty:
            data_feed[inst.symbol] = df

    strategy = EMAMomentumBreakout(params=config.strategy.params)
    risk_manager = RiskManager(risk_config=config.risk)
    backtester = Backtester(
        strategy=strategy,
        risk_manager=risk_manager,
        initial_capital=config.risk.initial_capital,
    )

    results = backtester.run(data_feed)

    print("\n" + "=" * 60)
    print("BACKTEST PERFORMANCE REPORT")
    print("=" * 60)
    for k, v in results.items():
        if k in ("equity_df", "equity_curve", "trades_list"):
            continue
        key_str = k.replace("_", " ").title()
        if "Pct" in key_str or "Rate" in key_str:
            print(f"  {key_str:<28}: {v}%")
        elif "Count" in key_str or "Trades" in key_str or "Positions" in key_str:
            print(f"  {key_str:<28}: {v}")
        elif "Profit" in key_str or "Loss" in key_str or "Capital" in key_str or "Value" in key_str or "Pnl" in key_str:
            print(f"  {key_str:<28}: ₹{v:,.2f}")
        else:
            print(f"  {key_str:<28}: {v}")
    print("=" * 60)


def run_bot(mode: str = "paper"):
    """Runs the trading bot in paper or live mode."""
    print("=" * 60)
    print(f"STARTING {config.app_name.upper()} [MODE: {mode.upper()}]")
    print("=" * 60)

    kite_client = None
    if mode == "live" or (config.credentials.api_key and config.credentials.api_secret):
        try:
            auth_mgr = KiteAuthManager(
                api_key=config.credentials.api_key,
                api_secret=config.credentials.api_secret,
            )
            kite_client = auth_mgr.initialize_client()
        except Exception as e:
            if mode == "live":
                logger.error(f"Cannot start LIVE mode without active Kite session: {e}")
                sys.exit(1)
            else:
                logger.warning(f"Could not connect to Kite ({e}). Running in offline paper simulation mode.")

    notifier = Notifier(
        bot_token=config.credentials.telegram_bot_token,
        chat_id=config.credentials.telegram_chat_id,
    )
    risk_manager = RiskManager(risk_config=config.risk)
    paper_broker = PaperBroker(initial_capital=config.risk.initial_capital)
    order_manager = OrderManager(
        mode=mode,
        kite_client=kite_client,
        risk_manager=risk_manager,
        paper_broker=paper_broker,
        notifier=notifier,
        exchange=config.market.exchange,
        product=config.market.product,
    )
    strategy = EMAMomentumBreakout(params=config.strategy.params)
    data_mgr = HistoricalDataManager(kite_client=kite_client)

    notifier.send_message(f"🚀 <b>Trading Bot Started</b> in <b>{mode.upper()}</b> mode.")

    # Periodic scan loop
    print(f"Scanning {len(config.watchlist)} watchlist symbols on {config.market.timeframe} timeframe...")
    try:
        to_date = datetime.now()
        from_date = to_date - timedelta(days=300)

        for inst in config.watchlist:
            df = data_mgr.get_historical_candles(
                symbol=inst.symbol,
                instrument_token=inst.token or 0,
                from_date=from_date,
                to_date=to_date,
                interval=config.market.timeframe,
            )
            if df.empty:
                continue

            signal = strategy.generate_signal(df, inst.symbol)
            if signal:
                order_manager.execute_signal(signal)
            else:
                logger.info(f"No signal for {inst.symbol} at latest candle.")

        print(f"\nCycle complete. Active Positions: {len(order_manager.get_open_positions())}")
        if mode == "paper":
            print(f"Paper Portfolio Value: ₹{paper_broker.portfolio_value:,.2f} | Realized P&L: ₹{paper_broker.total_realized_pnl:,.2f}")

    except KeyboardInterrupt:
        print("\nStopping bot...")
    except Exception as e:
        logger.error(f"Error in bot execution loop: {e}")
        notifier.send_message(f"⚠️ Bot encountered an error: {e}", level="ERROR")


def main():
    parser = argparse.ArgumentParser(description="Zerodha Algorithmic Trading System")
    parser.add_argument(
        "--mode",
        choices=["paper", "live", "backtest"],
        default=config.mode,
        help="Execution mode (default from config/settings.yaml)",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=180,
        help="Number of days for historical backtest (default: 180)",
    )
    parser.add_argument(
        "--auth",
        action="store_true",
        help="Run interactive Kite authentication helper",
    )

    args = parser.parse_args()

    if args.auth:
        handle_auth()
    elif args.mode == "backtest":
        run_backtest(days=args.days)
    else:
        run_bot(mode=args.mode)


if __name__ == "__main__":
    main()
