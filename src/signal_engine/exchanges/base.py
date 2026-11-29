from abc import ABC, abstractmethod

from signal_engine.domain.models import Candle


class ExchangeError(Exception):
    """Raised when an exchange call fails or returns unusable data."""


class ExchangeClient(ABC):
    name: str

    @abstractmethod
    def fetch_candles(
        self, symbol: str, timeframe: int, start_ts: int, end_ts: int
    ) -> list[Candle]:
        """Return candles with start_ts <= open time <= end_ts, oldest first."""