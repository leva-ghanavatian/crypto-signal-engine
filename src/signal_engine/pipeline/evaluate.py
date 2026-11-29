import logging
from dataclasses import dataclass, field

from signal_engine.config.settings import get_settings
from signal_engine.storage.indicator_repository import IndicatorRepository
from signal_engine.storage.signal_repository import SignalRepository
from signal_engine.storage.symbol_repository import SymbolRepository
from signal_engine.strategies.base import Strategy

logger = logging.getLogger(__name__)


@dataclass
class EvaluateReport:
    new_signals: int = 0
    ok: int = 0
    failed: list[str] = field(default_factory=list)


class SignalService:
    def __init__(self, indicators: IndicatorRepository, signals: SignalRepository,
                 symbols: SymbolRepository, strategies: list[Strategy]) -> None:
        self._indicators, self._signals = indicators, signals
        self._symbols, self._strategies = symbols, strategies

    def evaluate_symbol(self, exchange: str, symbol: str, timeframe: int, strategy: Strategy) -> int:
        tf_seconds = timeframe * 60
        last = self._signals.get_last_ts(exchange, symbol, timeframe, strategy.name, strategy.version)
        from_ts = 0 if last is None else last - strategy.lookback_rows * tf_seconds

        window = self._indicators.load_window(exchange, symbol, timeframe, from_ts)
        if window.empty or (last is not None and window["ts"].iloc[-1] <= last):
            return 0

        result = strategy.evaluate(window)
        if last is not None:
            result = result[result["ts"] > last]
        return self._signals.insert_missing(
            exchange, symbol, timeframe, strategy.name, strategy.version, result)

    def evaluate_all(self, exchange: str, timeframe: int | None = None) -> EvaluateReport:
        timeframe = timeframe or get_settings().timeframe
        report = EvaluateReport()
        for symbol in self._symbols.get_active(exchange):
            try:
                for strategy in self._strategies:
                    report.new_signals += self.evaluate_symbol(exchange, symbol, timeframe, strategy)
                report.ok += 1
            except Exception:                      # one bad symbol must not stop the run
                logger.exception("signal evaluation failed for %s", symbol)
                report.failed.append(symbol)
        logger.info("signals done: %d ok, %d failed, %d new signals",
                    report.ok, len(report.failed), report.new_signals)
        return report