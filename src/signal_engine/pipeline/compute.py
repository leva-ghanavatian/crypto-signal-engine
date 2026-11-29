import logging
from dataclasses import dataclass, field

import pandas as pd

from signal_engine.config.settings import get_settings
from signal_engine.domain.indicator_columns import RAW_COLUMNS
from signal_engine.indicators.engine import compute_indicators
from signal_engine.storage.candle_repository import CandleRepository
from signal_engine.storage.indicator_repository import IndicatorRepository
from signal_engine.storage.symbol_repository import SymbolRepository

logger = logging.getLogger(__name__)


@dataclass
class ComputeReport:
    new_rows: int = 0
    ok: int = 0
    failed: list[str] = field(default_factory=list)


class IndicatorService:
    def __init__(self, candles: CandleRepository, indicators: IndicatorRepository,
                 symbols: SymbolRepository) -> None:
        self._candles, self._indicators, self._symbols = candles, indicators, symbols

    def compute_symbol(self, exchange: str, symbol: str, timeframe: int) -> int:
        tf_seconds = timeframe * 60
        last = self._indicators.get_last_ts(exchange, symbol, timeframe)
        # Recursive indicators (EMA, RSI, ATR...) need history before the first new row.
        from_ts = 0 if last is None else last - get_settings().indicator_warmup_candles * tf_seconds

        window = self._candles.load_window(exchange, symbol, timeframe, from_ts)
        if window.empty or (last is not None and window["ts"].iloc[-1] <= last):
            return 0

        gaps = int((window["ts"].diff().dropna() != tf_seconds).sum())
        if gaps:
            logger.warning("%s: %d gap(s) in candle window; indicators span the gap", symbol, gaps)

        values = compute_indicators(window, tz=get_settings().timezone)
        result = pd.concat([window[["ts", *RAW_COLUMNS]], values], axis=1)
        if last is not None:
            result = result[result["ts"] > last]
        return self._indicators.insert_missing(exchange, symbol, timeframe, result)

    def compute_all(self, exchange: str, timeframe: int | None = None) -> ComputeReport:
        timeframe = timeframe or get_settings().timeframe
        report = ComputeReport()
        for symbol in self._symbols.get_active(exchange):
            try:
                report.new_rows += self.compute_symbol(exchange, symbol, timeframe)
                report.ok += 1
            except Exception:                      # one bad symbol must not stop the run
                logger.exception("indicator computation failed for %s", symbol)
                report.failed.append(symbol)
        logger.info("indicators done: %d ok, %d failed, %d new rows",
                    report.ok, len(report.failed), report.new_rows)
        return report