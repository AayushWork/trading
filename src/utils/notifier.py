import requests
from typing import Optional
from src.utils.logger import get_logger

logger = get_logger("notifier")


class Notifier:
    """Dispatches alerts (Telegram, Discord, Console) for order fills, errors, and summaries."""

    def __init__(self, bot_token: Optional[str] = None, chat_id: Optional[str] = None):
        self.bot_token = bot_token
        self.chat_id = chat_id

    def send_message(self, message: str, level: str = "INFO"):
        """Sends message to console and Telegram if credentials are set."""
        if level == "ERROR":
            logger.error(message)
        elif level == "WARNING":
            logger.warning(message)
        else:
            logger.info(message)

        if self.bot_token and self.chat_id:
            try:
                url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
                payload = {
                    "chat_id": self.chat_id,
                    "text": message,
                    "parse_mode": "HTML",
                }
                response = requests.post(url, json=payload, timeout=5)
                if response.status_code != 200:
                    logger.warning(f"Failed to send Telegram alert: {response.text}")
            except Exception as e:
                logger.warning(f"Error sending Telegram notification: {e}")
