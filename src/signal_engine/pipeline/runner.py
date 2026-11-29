import logging
import time
from dataclasses import dataclass, field

from signal_engine.exchanges.nobitex import NobitexClient
from signal_engine.ingestion.service import IngestionReport, IngestionService
from signal_engine.pipeline.compute import ComputeReport, IndicatorService
from signal_engine.pipeline.evaluate import EvaluateReport, SignalService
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
    errors: dict[str, str] = field(default_factory=dict)       # stage -> exception, if a stage crashed
    seconds: float = 0.0

    @property
    def ok(self) -> bool:
        stages = (self.ingest, self.compute, self.evaluate)
        return not self.errors and all(s is not None and not s.failed for s in stages)


class PipelineRunner:
    """ingest -> compute -> evaluate. A crashed stage is recorded and the next one still runs:
    every stage is idempotent, so running on slightly stale data is harmless."""

    def __init__(self, ingestion: IngestionService, indicators: IndicatorService,
                 signals: SignalService, exchange: str) -> None:
        self.ingestion, self.indicators, self.signals, self.exchange = ingestion, indicators, signals, exchange

    def run(self, timeframe: int | None = None) -> PipelineReport:
        started, report = time.monotonic(), PipelineReport()
        stages = (
            ("ingest", lambda: self.ingestion.ingest_all(timeframe)),
            ("compute", lambda: self.indicators.compute_all(self.exchange, timeframe)),
            ("evaluate", lambda: self.signals.evaluate_all(self.exchange, timeframe)),
        )
        for name, call in stages:
            try:
                setattr(report, name, call())
            except Exception as exc:
                logger.exception("pipeline stage %r crashed", name)
                report.errors[name] = repr(exc)
        report.seconds = time.monotonic() - started
        logger.info("pipeline finished in %.1fs (ok=%s, errors=%s)", report.seconds, report.ok, list(report.errors))
        return report


def build_runner() -> PipelineRunner:
    client = NobitexClient()
    candles, indicators = CandleRepository(), IndicatorRepository()
    signals, symbols = SignalRepository(), SymbolRepository()
    return PipelineRunner(
        IngestionService(client, candles, symbols),
        IndicatorService(candles, indicators, symbols),
        SignalService(indicators, signals, symbols, load_strategies()),
        exchange=client.name,
    )