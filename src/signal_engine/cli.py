import argparse
import sys

from signal_engine.domain.trade_plan import DEFAULT_FEE_RATE


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="signal-engine", description="Crypto signal engine")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("seed-symbols", help="load configs/symbols.yaml into the symbols table")
    sub.add_parser("ingest", help="fetch new candles into raw_candles")
    sub.add_parser("compute", help="compute indicators for new candles")
    sub.add_parser("evaluate", help="evaluate strategies and write signals")
    sub.add_parser("run", help="ingest -> compute -> evaluate, once")

    schedule = sub.add_parser("schedule", help="run the pipeline after every candle close")
    schedule.add_argument("--no-initial-run", action="store_true",
                          help="wait for the next candle instead of running immediately")

    plan = sub.add_parser("plan", help="take-profit / stop-loss calculator (needs no database)")
    plan.add_argument("--entry", type=float, required=True, help="entry price per coin")
    plan.add_argument("--qty", type=float, required=True, help="number of coins")
    plan.add_argument("--tp", type=float, required=True, help="take profit, percent price move")
    plan.add_argument("--sl", type=float, required=True, help="stop loss, percent price move")
    plan.add_argument("--fee", type=float, default=None,
                      help=f"fee per side as a fraction (default {DEFAULT_FEE_RATE}); use your own tier")
    
    bt = sub.add_parser("backtest", help="replay stored signals on stored candles")
    bt.add_argument("--strategy", default="composite")
    bt.add_argument("--version", default="1")
    bt.add_argument("--tp", type=float, default=3.0, help="take profit, percent")
    bt.add_argument("--sl", type=float, default=3.0, help="stop loss, percent")
    bt.add_argument("--max-hold", type=int, default=24, help="max candles to hold a trade")
    bt.add_argument("--fee", type=float, default=None, help="fee per side as a fraction (default: settings)")
    bt.add_argument("--slippage-bps", type=float, default=5.0, help="slippage per market-type fill")
    bt.add_argument("--entry", default="BUY,STRONG_BUY", help="signals that open a position")
    bt.add_argument("--exit-on", default="SELL,STRONG_SELL", help="signals that close a position ('' = none)")
    bt.add_argument("--split", type=float, default=None, help="in-sample fraction of the period, e.g. 0.7")
    bt.add_argument("--csv", default=None, help="write every trade to this CSV file")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "plan":                       # pure maths: no database, no logging setup
        from signal_engine.domain.trade_plan import plan_trade
        from signal_engine.reporting import format_trade_plan
        fee = DEFAULT_FEE_RATE if args.fee is None else args.fee
        try:
            plan = plan_trade(args.entry, args.qty, args.tp, args.sl, fee_rate=fee)
        except ValueError as exc:
            parser.error(str(exc))
        print(format_trade_plan(plan))
        return 0

    from signal_engine.config.logging_setup import setup_logging
    setup_logging()

    if args.command == "seed-symbols":
        from signal_engine.config.symbols import seed_symbols
        print(f"seeded {seed_symbols()} symbols")
        return 0

    if args.command == "schedule":
        from signal_engine.pipeline.scheduler import run_scheduler
        run_scheduler(run_immediately=not args.no_initial_run)
        return 0

    if args.command == "backtest":
        from signal_engine.backtest.engine import BacktestParams
        from signal_engine.backtest.service import BacktestService
        from signal_engine.config.settings import get_settings
        from signal_engine.exchanges.nobitex import NobitexClient
        from signal_engine.reporting import format_backtest
        from signal_engine.storage.candle_repository import CandleRepository
        from signal_engine.storage.signal_repository import SignalRepository
        from signal_engine.storage.symbol_repository import SymbolRepository
        settings = get_settings()
        split_list = lambda text: tuple(x.strip() for x in text.split(",") if x.strip())
        try:
            params = BacktestParams(
                timeframe=settings.timeframe,
                take_profit_pct=args.tp,
                stop_loss_pct=args.sl,
                max_hold_candles=args.max_hold,
                slippage_bps=args.slippage_bps,
                fee_rate=settings.trading_fee_rate if args.fee is None else args.fee,
                entry_signals=split_list(args.entry),
                exit_signals=split_list(args.exit_on))
            result = BacktestService(CandleRepository(), SignalRepository(), SymbolRepository()).run(
                NobitexClient.name, args.strategy, args.version, params, split=args.split)
        except ValueError as exc:
            parser.error(str(exc))
        print(format_backtest(result, settings.timezone))
        if args.csv:
            result.trades.to_csv(args.csv, index=False)
            print(f"trades written to {args.csv}")
        return 0
    
    from signal_engine.pipeline.runner import build_runner
    runner = build_runner()
    if args.command == "run":
        return 0 if runner.run().ok else 1
    stage = {
        "ingest": lambda: runner.ingestion.ingest_all(),
        "compute": lambda: runner.indicators.compute_all(runner.exchange),
        "evaluate": lambda: runner.signals.evaluate_all(runner.exchange),
    }[args.command]
    return 1 if stage().failed else 0                # non-zero exit code if any symbol failed
    

if __name__ == "__main__":
    sys.exit(main())