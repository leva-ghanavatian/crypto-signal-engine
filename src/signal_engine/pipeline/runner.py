import logging
import time
from dataclasses import dataclass, field

from signal_engine.pipeline.watch import PositionWatcher, build_watcher    
from signal_engine.exchanges.nobitex import NobitexClient
from signal_engine.ingestion.service import (
    IngestionReport,
    IngestionService,
)
from signal_engine.notifications.service import SignalNotifier, build_notifier
from signal_engine.pipeline.compute import (
    ComputeReport,
    IndicatorService,
)
from signal_engine.pipeline.evaluate import (
    EvaluateReport,
    SignalService,
)
from signal_engine.storage.candle_repository import CandleRepository
from signal_engine.storage.indicator_repository import IndicatorRepository
from signal_engine.storage.signal_repository import SignalRepository
from signal_engine.storage.symbol_repository import SymbolRepository
from signal_engine.strategies.registry import load_strategies

logger = logging.getLogger(__name__)


@dataclass
class PipelineReport:
    ingest: IngestionReport | None = None
    compute: ComputeReport | None = None
    evaluate: EvaluateReport | None = None

    errors: dict[str, str] = field(
        default_factory=dict
    )

    notified: int = 0          # Telegram messages sent in this run
    watched: int = 0 
    seconds: float = 0.0

    @property
    def ok(self) -> bool:
        stages = (
            self.ingest,
            self.compute,
            self.evaluate,
        )

        return (
            not self.errors
            and all(
                stage is not None
                and not stage.failed
                and stage.ok > 0
                for stage in stages
            )
        )


class PipelineRunner:
    """
    Executes:
        ingest -> compute -> evaluate -> notify (optional)

    If a stage crashes, the error is recorded.
    A notification failure is logged but never affects report.ok.
    """

    def __init__(
        self,
        ingestion: IngestionService,
        indicators: IndicatorService,
        signals: SignalService,
        exchange: str,
        notifier: SignalNotifier | None = None,
        watcher: PositionWatcher | None = None,
    ) -> None:

        self.ingestion = ingestion
        self.indicators = indicators
        self.signals = signals
        self.exchange = exchange
        self.notifier = notifier
        self.watcher = watcher

    def run(
        self,
        timeframe: int | None = None,
    ) -> PipelineReport:

        started = time.monotonic()
        report = PipelineReport()

        stages = (
            (
                "ingest",
                lambda: self.ingestion.ingest_all(timeframe),
            ),
            (
                "compute",
                lambda: self.indicators.compute_all(
                    self.exchange,
                    timeframe,
                ),
            ),
            (
                "evaluate",
                lambda: self.signals.evaluate_all(
                    self.exchange,
                    timeframe,
                ),
            ),
        )

        for name, call in stages:
            try:
                setattr(report, name, call())

            except Exception as exc:
                logger.exception(
                    "Pipeline stage %r crashed",
                    name,
                )

                report.errors[name] = repr(exc)

        # Alerts: runs after evaluate, must never break the pipeline.
        if self.notifier is not None and report.evaluate is not None:
            try:
                report.notified = self.notifier.notify_new(
                    self.exchange,
                    timeframe,
                )
            except Exception:
                logger.exception("Notification stage crashed")
                
        if self.watcher is not None:
            try:
                report.watched = self.watcher.watch(self.exchange, timeframe).checked
            except Exception:
                logger.exception("Position watcher crashed")        

        report.seconds = time.monotonic() - started

        logger.info(
            "Pipeline finished in %.1fs "
            "(ok=%s, notified=%d, errors=%s)",
            report.seconds,
            report.ok,
            report.notified,
            list(report.errors),
        )

        return report


def build_runner() -> PipelineRunner:

    client = NobitexClient()

    candles = CandleRepository()
    indicators = IndicatorRepository()

    signals = SignalRepository()
    symbols = SymbolRepository()

    strategies = load_strategies()

    return PipelineRunner(
        IngestionService(
            client,
            candles,
            symbols,
        ),
        IndicatorService(
            candles,
            indicators,
            symbols,
        ),
        SignalService(
            indicators,
            signals,
            symbols,
            strategies,
        ),
        exchange=client.name,
        notifier=build_notifier(),      # None when TELEGRAM_ENABLED is false
        watcher=build_watcher(),
    )