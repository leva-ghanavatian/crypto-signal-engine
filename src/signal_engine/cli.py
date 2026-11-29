import argparse

from signal_engine.config.logging_setup import setup_logging
from signal_engine.config.symbols import seed_symbols
from signal_engine.exchanges.nobitex import NobitexClient
from signal_engine.ingestion.service import IngestionService
from signal_engine.storage.candle_repository import CandleRepository
from signal_engine.storage.symbol_repository import SymbolRepository
from signal_engine.pipeline.compute import IndicatorService
from signal_engine.storage.indicator_repository import IndicatorRepository
from signal_engine.pipeline.evaluate import SignalService
from signal_engine.storage.signal_repository import SignalRepository
from signal_engine.strategies.registry import load_strategies

def main() -> None:
    parser = argparse.ArgumentParser(prog="signal-engine")
    parser.add_argument("command", choices=["seed-symbols", "ingest", "compute", "evaluate"])
    args = parser.parse_args()
    setup_logging()

    if args.command == "seed-symbols":
        print(f"seeded {seed_symbols()} symbols")
    elif args.command == "ingest":
        IngestionService(NobitexClient(), CandleRepository(), SymbolRepository()).ingest_all()
    elif args.command == "compute":
        IndicatorService(CandleRepository(), IndicatorRepository(), SymbolRepository()).compute_all(NobitexClient.name)
    elif args.command == "evaluate":
        SignalService(IndicatorRepository(), SignalRepository(), SymbolRepository(),
                      load_strategies()).evaluate_all(NobitexClient.name)
if __name__ == "__main__":
    main()