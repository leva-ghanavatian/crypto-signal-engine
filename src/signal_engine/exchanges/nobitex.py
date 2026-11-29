import logging
import time

import requests

from signal_engine.config.settings import get_settings
from signal_engine.domain.models import Candle
from signal_engine.exchanges.base import ExchangeClient, ExchangeError

logger = logging.getLogger(__name__)


class NobitexClient(ExchangeClient):
    name = "nobitex"

    def __init__(self, session: requests.Session | None = None) -> None:
        self._settings = get_settings()
        self._session = session or requests.Session()

    def fetch_candles(
        self, symbol: str, timeframe: int, start_ts: int, end_ts: int
    ) -> list[Candle]:
        payload = self._get_history(symbol, timeframe, start_ts, end_ts)

        status = payload.get("s")
        if status == "no_data":
            return []
        if status != "ok":
            raise ExchangeError(f"{symbol}: unexpected status {status!r}")

        try:
            return [
                Candle(self.name, symbol, timeframe, int(t), float(o), float(h),
                       float(l), float(c), float(v))
                for t, o, h, l, c, v in zip(
                    payload["t"], payload["o"], payload["h"],
                    payload["l"], payload["c"], payload["v"],
                )
            ]
        except (KeyError, TypeError, ValueError) as exc:
            raise ExchangeError(f"{symbol}: malformed candle payload ({exc})") from exc

    def _get_history(self, symbol: str, timeframe: int, start_ts: int, end_ts: int) -> dict:
        s = self._settings
        url = f"{s.nobitex_base_url}/market/udf/history"
        params = {"symbol": symbol, "resolution": str(timeframe),
                  "from": start_ts, "to": end_ts}

        for attempt in range(1, s.max_retries + 1):
            try:
                response = self._session.get(url, params=params, timeout=s.request_timeout)
                if response.status_code == 429:               # rate limited
                    wait = float(response.headers.get("Retry-After", s.retry_backoff_seconds * attempt))
                    raise requests.RequestException(f"rate limited, retry in {wait}s")
                response.raise_for_status()
                return response.json()
            except (requests.RequestException, ValueError) as exc:
                logger.warning("%s attempt %d/%d failed: %s", symbol, attempt, s.max_retries, exc)
                if attempt == s.max_retries:
                    raise ExchangeError(f"{symbol}: all {s.max_retries} attempts failed") from exc
                time.sleep(s.retry_backoff_seconds * 2 ** (attempt - 1))   # exponential backoff