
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
    def __init__(
        self,
        indicators: IndicatorRepository,
        signals: SignalRepository,
        symbols: SymbolRepository,
        strategies: list[Strategy],
    ) -> None:
        self._indicators = indicators
        self._signals = signals
        self._symbols = symbols
        self._strategies = strategies

    def evaluate_symbol(
        self,
        exchange: str,
        symbol: str,
        timeframe: int,
        strategy: Strategy,
    ) -> int:

        tf_seconds = timeframe * 60

        last = self._signals.get_last_ts(
            exchange,
            symbol,
            timeframe,
            strategy.name,
            strategy.version,
        )

        from_ts = (
            0
            if last is None
            else last - strategy.lookback_rows * tf_seconds
        )

        window = self._indicators.load_window(
            exchange,
            symbol,
            timeframe,
            from_ts,
        )

        if window.empty or (
            last is not None
            and window["ts"].iloc[-1] <= last
        ):
            return 0

        result = strategy.evaluate(window)

        # First run: skip the first 100 rows because
        # recursive indicators may not have converged.
        MIN_ROWS = 100

        if last is None:
            if len(window) > MIN_ROWS:
                first_valid_ts = window["ts"].iloc[MIN_ROWS]
                result = result[
                    result["ts"] >= first_valid_ts
                ]
            else:
                result = result.iloc[0:0].copy()

        # Incremental run: only save signals newer
        # than the last saved signal.
        else:
            result = result[result["ts"] > last]

        return self._signals.insert_missing(
            exchange,
            symbol,
            timeframe,
            strategy.name,
            strategy.version,
            result,
        )

    def evaluate_all(
        self,
        exchange: str,
        timeframe: int | None = None,
    ) -> EvaluateReport:

        timeframe = timeframe or get_settings().timeframe
        report = EvaluateReport()

        for symbol in self._symbols.get_active(exchange):

            symbol_failed = False

            # Each strategy is evaluated independently.
            for strategy in self._strategies:

                try:
                    inserted = self.evaluate_symbol(
                        exchange,
                        symbol,
                        timeframe,
                        strategy,
                    )

                    report.new_signals += inserted

                except Exception:
                    logger.exception(
                        "Strategy %s failed for %s",
                        strategy.name,
                        symbol,
                    )

                    report.failed.append(
                        f"{symbol}:{strategy.name}"
                    )

                    symbol_failed = True

            if not symbol_failed:
                report.ok += 1

        logger.info(
            "signals done: %d symbols ok, "
            "%d strategy failures, %d new signals",
            report.ok,
            len(report.failed),
            report.new_signals,
        )

        return report
