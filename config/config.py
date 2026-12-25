import os
import yaml
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional
from dotenv import load_dotenv

# Base paths
BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = BASE_DIR / "config"
SETTINGS_FILE = CONFIG_DIR / "settings.yaml"

# Load .env file
load_dotenv(BASE_DIR / ".env")


@dataclass
class InstrumentConfig:
    symbol: str
    exchange: str = "NSE"
    token: Optional[int] = None


@dataclass
class RiskConfig:
    initial_capital: float = 100000.0
    max_risk_per_trade_percent: float = 1.0
    max_capital_per_trade_percent: float = 25.0
    max_daily_loss_percent: float = 2.0
    max_open_positions: int = 3
    reward_risk_ratio: float = 2.0
    sizing_mode: str = "full_capital"


@dataclass
class MarketConfig:
    exchange: str = "NSE"
    product: str = "CNC"  # CNC or MIS
    timeframe: str = "day"
    start_time: str = "09:15"
    end_time: str = "15:15"
    intraday_square_off: str = "15:15"


@dataclass
class StrategyConfig:
    name: str = "EMAMomentumBreakout"
    params: Dict[str, Any] = field(default_factory=dict)


@dataclass
class CredentialsConfig:
    api_key: str = ""
    api_secret: str = ""
    user_id: Optional[str] = None
    password: Optional[str] = None
    totp_secret: Optional[str] = None
    telegram_bot_token: Optional[str] = None
    telegram_chat_id: Optional[str] = None


class Config:
    def __init__(self, settings_path: Path = SETTINGS_FILE):
        self.settings_path = settings_path
        self._raw_settings = self._load_yaml()

        # Credentials from Environment
        self.credentials = CredentialsConfig(
            api_key=os.getenv("KITE_API_KEY", ""),
            api_secret=os.getenv("KITE_API_SECRET", ""),
            user_id=os.getenv("KITE_USER_ID"),
            password=os.getenv("KITE_PASSWORD"),
            totp_secret=os.getenv("KITE_TOTP_SECRET"),
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN"),
            telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID"),
        )

        # App Settings
        app_cfg = self._raw_settings.get("app", {})
        self.app_name = app_cfg.get("name", "Zerodha Algo Trading System")
        self.version = app_cfg.get("version", "1.0.0")
        self.mode = os.getenv("TRADING_MODE", app_cfg.get("mode", "paper")).lower()
        self.log_level = app_cfg.get("log_level", "INFO")

        # Capital & Risk
        risk_cfg = self._raw_settings.get("capital_and_risk", {})
        self.risk = RiskConfig(
            initial_capital=float(risk_cfg.get("initial_capital", 100000.0)),
            max_risk_per_trade_percent=float(risk_cfg.get("max_risk_per_trade_percent", 1.0)),
            max_capital_per_trade_percent=float(risk_cfg.get("max_capital_per_trade_percent", 25.0)),
            max_daily_loss_percent=float(risk_cfg.get("max_daily_loss_percent", 2.0)),
            max_open_positions=int(risk_cfg.get("max_open_positions", 3)),
            reward_risk_ratio=float(risk_cfg.get("reward_risk_ratio", 2.0)),
        )

        # Market
        market_cfg = self._raw_settings.get("market", {})
        hours_cfg = market_cfg.get("trading_hours", {})
        self.market = MarketConfig(
            exchange=market_cfg.get("exchange", "NSE"),
            product=market_cfg.get("product", "CNC"),
            timeframe=market_cfg.get("timeframe", "day"),
            start_time=hours_cfg.get("start_time", "09:15"),
            end_time=hours_cfg.get("end_time", "15:15"),
            intraday_square_off=hours_cfg.get("intraday_square_off", "15:15"),
        )

        # Strategy
        strat_cfg = self._raw_settings.get("strategy", {})
        self.strategy = StrategyConfig(
            name=strat_cfg.get("name", "EMAMomentumBreakout"),
            params=strat_cfg.get("params", {}),
        )

        # Watchlist
        raw_watchlist = self._raw_settings.get("watchlist", [])
        self.watchlist: List[InstrumentConfig] = [
            InstrumentConfig(
                symbol=item.get("symbol"),
                exchange=item.get("exchange", "NSE"),
                token=item.get("token"),
            )
            for item in raw_watchlist
        ]

    def _load_yaml(self) -> Dict[str, Any]:
        if not self.settings_path.exists():
            return {}
        with open(self.settings_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}

    def get_instrument_tokens(self) -> List[int]:
        return [i.token for i in self.watchlist if i.token is not None]


# Global singleton instance
config = Config()
