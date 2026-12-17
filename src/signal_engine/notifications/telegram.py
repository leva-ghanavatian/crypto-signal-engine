import logging
import time

import requests

logger = logging.getLogger(__name__)


class TelegramError(Exception):
    pass


class TelegramNotifier:
    name = "telegram"
    def __init__(self, token: str, chat_id: str, proxy: str = "",
                 timeout: int = 15, retries: int = 3) -> None:
        if not token or not chat_id:
            raise ValueError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required")
        self._url = f"https://api.telegram.org/bot{token}/sendMessage"
        self._chat_id = chat_id
        self._proxies = {"http": proxy, "https": proxy} if proxy else None
        self._timeout, self._retries = timeout, retries

    def send(self, text: str, subject: str | None = None) -> None:    
        payload = {"chat_id": self._chat_id, "text": text, "parse_mode": "HTML",
                   "disable_web_page_preview": True}
        for attempt in range(1, self._retries + 1):
            try:
                resp = requests.post(self._url, json=payload,
                                     timeout=self._timeout, proxies=self._proxies)
            except requests.RequestException as exc:
                # never log str(exc): it contains the URL, which contains the bot token
                logger.warning("telegram attempt %d/%d failed (%s)",
                               attempt, self._retries, type(exc).__name__)
                time.sleep(2 * attempt)
                continue
            if resp.status_code == 200:
                return
            if resp.status_code == 429:
                try:
                    wait = resp.json()["parameters"]["retry_after"]
                except (ValueError, KeyError):
                    wait = 5
                time.sleep(wait + 1)
                continue
            raise TelegramError(f"telegram rejected message: HTTP {resp.status_code} {resp.text[:200]}")
        raise TelegramError("telegram unreachable after retries")