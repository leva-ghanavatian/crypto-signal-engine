import logging
import time
from dataclasses import dataclass, field

from signal_engine.config.settings import get_settings
from signal_engine.exchanges.base import ExchangeClient, ExchangeError
from signal_engine.storage.candle_repository import CandleRepository
from signal_engine.storage.symbol_repository import SymbolRepository

logger = logging.getLogger(__name__)


@dataclass
class IngestionReport:
    new_candles: int = 0
    ok: int = 0
    failed: list[str] = field(default_factory=list)


class IngestionService:
    def __init__(self, client: ExchangeClient, candles: CandleRepository,
                 symbols: SymbolRepository) -> None:
        self._client, self._candles, self._symbols = client, candles, symbols

    def ingest_symbol(self, symbol: str, timeframe: int, now_ts: int) -> int:
        tf_seconds = timeframe * 60
        last_ts = self._candles.get_last_ts(self._client.name, symbol, timeframe)
        if last_ts is None:                       # first run: backfill warm-up history
            start = now_ts - get_settings().fetch_lookback_candles * tf_seconds
        else:                                     # later runs: only what's missing (fills gaps too)
            start = last_ts + tf_seconds
        if start > now_ts:
            return 0

        fetched = self._client.fetch_candles(symbol, timeframe, start, now_ts)
        closed = [c for c in fetched if c.is_closed(now_ts)]     # never store the forming candle
        return self._candles.insert_missing(closed)

    def ingest_all(self, timeframe: int | None = None) -> IngestionReport:
        timeframe = timeframe or get_settings().timeframe
        now_ts, report = int(time.time()), IngestionReport()
        for symbol in self._symbols.get_active(self._client.name):
            try:
                report.new_candles += self.ingest_symbol(symbol, timeframe, now_ts)
                report.ok += 1
            except ExchangeError as exc:          # one bad symbol must not stop the run
                logger.error("ingest failed for %s: %s", symbol, exc)
                report.failed.append(symbol)
        logger.info("ingestion done: %d ok, %d failed, %d new candles",
                    report.ok, len(report.failed), report.new_candles)
        return report