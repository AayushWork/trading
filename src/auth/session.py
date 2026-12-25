import json
import os
import threading
from datetime import datetime, date
from pathlib import Path
from typing import Optional, Any, Callable
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

try:
    from kiteconnect import KiteConnect
except ImportError:
    KiteConnect = None

from src.utils.logger import get_logger

logger = get_logger("auth")


class KiteAuthManager:
    """Manages Zerodha Kite Connect authentication, token caching, and session lifecycle."""

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        cache_file: Optional[Path] = None,
    ):
        self.api_key = api_key
        self.api_secret = api_secret
        self.cache_file = cache_file or (Path(__file__).resolve().parent.parent.parent / ".token_cache.json")
        self.kite: Any = None
        self.access_token: Optional[str] = None

    def initialize_client(self) -> Any:
        """Initializes and returns an authenticated KiteConnect client instance."""
        if not self.api_key or not self.api_secret:
            raise ValueError("Kite API Key and API Secret must be set in environment (.env).")

        if KiteConnect is None:
            raise ImportError(
                "kiteconnect package is not installed. Please install dependencies via `pip install -r requirements.txt`"
            )

        self.kite = KiteConnect(api_key=self.api_key)

        # Check for cached valid access token from today
        token = self._load_cached_token()
        if token:
            logger.info("Found valid cached access token for today. Authenticating...")
            self.access_token = token
            self.kite.set_access_token(token)
            return self.kite

        logger.info("No valid cached token found. New session required.")
        return self.kite

    def get_login_url(self) -> str:
        """Returns the login URL for manual authorization."""
        if not self.kite:
            if KiteConnect is None:
                raise ImportError("kiteconnect package is required.")
            self.kite = KiteConnect(api_key=self.api_key)
        return self.kite.login_url()

    def generate_session_from_request_token(self, request_token: str) -> str:
        """Generates access token from request token and saves it to local cache."""
        if not self.kite:
            if KiteConnect is None:
                raise ImportError("kiteconnect package is required.")
            self.kite = KiteConnect(api_key=self.api_key)

        data = self.kite.generate_session(request_token, api_secret=self.api_secret)
        token = str(data["access_token"])
        self.access_token = token
        self.kite.set_access_token(token)
        self._save_token(token)
        logger.info("Session established successfully and token cached.")
        return token

    def _load_cached_token(self) -> Optional[str]:
        """Loads access token if cache file exists and is from the current trading day."""
        if not self.cache_file.exists():
            return None

        try:
            with open(self.cache_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                cached_date = data.get("date")
                token = data.get("access_token")

                today_str = date.today().isoformat()
                if cached_date == today_str and token:
                    return token
        except Exception as e:
            logger.warning(f"Failed to read cached token: {e}")

        return None

    def _save_token(self, token: str):
        """Saves access token to cache file with today's date stamp."""
        try:
            data = {
                "date": date.today().isoformat(),
                "created_at": datetime.now().isoformat(),
                "access_token": token,
            }
            with open(self.cache_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.chmod(self.cache_file, 0o600)  # Restrict permissions
        except Exception as e:
            logger.warning(f"Could not cache access token: {e}")

    def is_authenticated(self) -> bool:
        """Returns True if a valid access token exists for today."""
        return self._load_cached_token() is not None

    def start_callback_listener(self, port: int = 5000, on_success: Optional[Callable[[str], None]] = None) -> threading.Thread:
        """Starts a background HTTP server on 127.0.0.1:5000 to automatically capture request_token on redirect."""
        auth_mgr = self

        class CallbackHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                parsed = urlparse(self.path)
                if parsed.path == "/callback":
                    params = parse_qs(parsed.query)
                    req_token = params.get("request_token", [None])[0]
                    if req_token:
                        try:
                            token = auth_mgr.generate_session_from_request_token(req_token)
                            if on_success:
                                on_success(token)
                            self.send_response(200)
                            self.send_header("Content-type", "text/html")
                            self.end_headers()
                            html = """
                            <html><body style="font-family:sans-serif; text-align:center; padding:50px; background:#0E1117; color:#00D084;">
                            <h2>✅ Zerodha Kite Authentication Successful!</h2>
                            <p style="color:#FAFAFA;">Access token cached for today. You can close this tab and return to Bob / Dashboard.</p>
                            </body></html>
                            """
                            self.wfile.write(html.encode("utf-8"))
                        except Exception as ex:
                            self.send_response(500)
                            self.send_header("Content-type", "text/html")
                            self.end_headers()
                            self.wfile.write(f"<h2>❌ Error generating session: {ex}</h2>".encode("utf-8"))
                    else:
                        self.send_response(400)
                        self.send_header("Content-type", "text/html")
                        self.end_headers()
                        self.wfile.write("<h2>❌ Missing request_token in callback URL</h2>".encode("utf-8"))
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                return  # Silence server logs

        def run_server():
            try:
                server = HTTPServer(("127.0.0.1", port), CallbackHandler)
                server.timeout = 1.0
                while not auth_mgr.is_authenticated():
                    server.handle_request()
                server.server_close()
            except Exception as e:
                logger.debug(f"Callback server stopped: {e}")

        thread = threading.Thread(target=run_server, daemon=True)
        thread.start()
        logger.info(f"Kite callback listener started on http://127.0.0.1:{port}/callback")
        return thread
