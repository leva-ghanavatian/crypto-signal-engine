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
    sub.add_parser("notify-test", help="send a test message to Telegram")
    sq = sub.add_parser("sql-queries", help="write the parameterised SQL files (defaults come from configs/alert_rules.yaml)")
    sq.add_argument("--out", default=None, help="output folder (default: sql/queries)")

    al = sub.add_parser("alerts", help="preview what the alert rules select from the database (sends nothing)")
    al.add_argument("--hours", type=int, default=48, help="how far back to look (default 48)")
    al.add_argument("--rule", default=None, help="only this rule name")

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
    
    add = sub.add_parser("position-add", help="record a coin you bought and start watching it")
    add.add_argument("--symbol", required=True, help="exchange symbol, e.g. BTCIRT")
    add.add_argument("--entry", type=float, required=True, help="price you paid per coin")
    add.add_argument("--qty", type=float, required=True, help="number of coins bought")
    add.add_argument("--tp", type=float, default=None, help="take profit, percent (default: NOTIFY_TP_PCT)")
    add.add_argument("--sl", type=float, default=None, help="stop loss, percent (default: NOTIFY_SL_PCT)")
    add.add_argument("--trail", type=float, default=None, help="trailing stop, percent below the peak (optional)")
    add.add_argument("--fee", type=float, default=None, help="fee per side as a fraction (default: settings)")
    add.add_argument("--note", default=None, help="free text, e.g. why you bought")

    pl = sub.add_parser("position-list", help="show watched positions with their last snapshot")
    pl.add_argument("--all", action="store_true", help="include closed positions")

    pc = sub.add_parser("position-close", help="mark a position as sold and stop watching it")
    pc.add_argument("--id", type=int, required=True)
    pc.add_argument("--price", type=float, required=True, help="price you sold at")
    pc.add_argument("--reason", default="MANUAL", help="e.g. TP, SL, MANUAL")

    wt = sub.add_parser("watch", help="check open positions once now (the scheduler does this every candle)")
    wt.add_argument("--digest", action="store_true", help="send the full status message even if one went out this hour")
    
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
    
    if args.command == "notify-test":
        from signal_engine.notifications.service import build_channels
        channels = build_channels()
        if not channels:
            print("no channel enabled: set EMAIL_ENABLED=true or TELEGRAM_ENABLED=true in .env")
            return 1
        failed = False
        for channel in channels:
            try:
                channel.send("✅ signal-engine: test message works", subject="signal-engine test")
                print(f"{channel.name}: test message sent")
            except Exception as exc:
                failed = True
                print(f"{channel.name}: FAILED - {exc}")
        return 1 if failed else 0

    if args.command == "sql-queries":
        from signal_engine.sql_queries import write_all
        for path in write_all(args.out):
            print(path)
        return 0

    if args.command == "alerts":
        return _alerts_command(args, parser)
    
    if args.command in ("position-add", "position-list", "position-close", "watch"):
        return _position_command(args, parser)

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

def _alerts_command(args, parser) -> int:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from signal_engine.config.alert_rules import load_alert_rules
    from signal_engine.config.settings import get_settings
    from signal_engine.exchanges.nobitex import NobitexClient
    from signal_engine.notifications.service import SignalNotifier
    from signal_engine.storage.notification_repository import NotificationRepository

    settings = get_settings()
    rules = [r for r in load_alert_rules() if args.rule in (None, r.name)]
    if not rules:
        parser.error(f"no enabled alert rule named {args.rule!r}")
    rows = SignalNotifier(NotificationRepository(), [], rules).preview(
        NobitexClient.name, settings.timeframe, args.hours)
    zone = ZoneInfo(settings.timezone)
    print(f"{len(rows)} signals picked by {len(rules)} rule(s) in the last {args.hours}h (nothing was sent)")
    for r in rows:
        opened = datetime.fromtimestamp(r["ts"], zone).strftime("%Y-%m-%d %H:%M")
        print(f"{opened}  {r['symbol']:<10} {r['strategy']:<26} {r['signal']:<34} {r['score']:>6.2f}  [{r['rule']}]")
    return 0
    
def _position_command(args, parser) -> int:
    import time

    from signal_engine.config.settings import get_settings
    from signal_engine.domain.trade_plan import net_pnl, plan_trade
    from signal_engine.exchanges.nobitex import NobitexClient
    from signal_engine.reporting import _money, format_trade_plan
    from signal_engine.storage.position_repository import PositionRepository
    from signal_engine.storage.symbol_repository import SymbolRepository

    settings, repo, exchange = get_settings(), PositionRepository(), NobitexClient.name

    if args.command == "position-add":
        tp = settings.notify_tp_pct if args.tp is None else args.tp
        sl = settings.notify_sl_pct if args.sl is None else args.sl
        fee = settings.trading_fee_rate if args.fee is None else args.fee
        if args.trail is not None and not 0 < args.trail < 100:
            parser.error("--trail must be a percent in (0, 100)")
        try:
            plan = plan_trade(args.entry, args.qty, tp, sl, fee_rate=fee)
        except ValueError as exc:
            parser.error(str(exc))
        symbol = args.symbol.upper()
        position_id = repo.add(
            exchange=exchange, symbol=symbol, entry_price=args.entry, quantity=args.qty, fee_rate=fee,
            tp_pct=tp, sl_pct=sl, trail_pct=args.trail, tp_price=plan.take_profit_price,
            sl_price=plan.stop_loss_price, break_even_price=plan.break_even_price,
            expected_net_profit=plan.net_profit, expected_net_loss=plan.net_loss,
            opened_at=int(time.time()), highest_price=args.entry, note=args.note)
        print(format_trade_plan(plan))
        print(f"position #{position_id} saved: {symbol} is now on the watch list")
        if symbol not in SymbolRepository().get_active(exchange):
            print(f"WARNING: {symbol} is not an active symbol, so no candles arrive for it. "
                  "Add it to configs/symbols.yaml under 'active' and run: signal-engine seed-symbols")
        return 0

    if args.command == "position-list":
        rows = repo.list_positions(exchange, only_open=not args.all)
        if not rows:
            print("no positions")
            return 0
        for p in rows:
            snap = repo.last_snapshot(p["id"])
            line = (f"#{p['id']:<4}{p['symbol']:<12}{p['status']:<7}entry {_money(p['entry_price'])}  "
                    f"qty {p['quantity']:,.8g}  TP {_money(p['tp_price'])}  SL {_money(p['sl_price'])}")
            if p["status"] == "CLOSED":
                _, pct = net_pnl(p["entry_price"], p["quantity"], p["close_price"], p["fee_rate"])
                line += f"  closed at {_money(p['close_price'])} ({pct:+.2%} net, {p['close_reason']})"
            elif snap:
                line += f"  | last {_money(snap['close_price'])}  P/L {snap['net_pnl_pct']:+.2%}"
            print(line)
        return 0

    if args.command == "position-close":
        pos = repo.get(args.id)
        if pos is None or pos["status"] != "OPEN":
            print(f"no open position #{args.id}")
            return 1
        repo.close(args.id, args.price, int(time.time()), args.reason.upper())
        amount, pct = net_pnl(pos["entry_price"], pos["quantity"], args.price, pos["fee_rate"])
        print(f"position #{args.id} ({pos['symbol']}) closed: net {_money(amount)} ({pct:+.2%}) after fees")
        return 0

    from signal_engine.pipeline.watch import build_watcher      # command == "watch"
    watcher = build_watcher()
    if watcher is None:
        print("watcher is disabled: set WATCH_ENABLED=true in .env")
        return 1
    result = watcher.watch(exchange, force_digest=args.digest)
    print(f"checked {result.checked} position(s), sent {result.messages} message(s)")
    return 1 if result.failed else 0

if __name__ == "__main__":
    sys.exit(main())