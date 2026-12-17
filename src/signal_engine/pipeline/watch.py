import logging
import time
from dataclasses import dataclass, field

from signal_engine.config.settings import get_settings
from signal_engine.domain.position_watch import Event, WatchRules, evaluate_position
from signal_engine.notifications.position_message import build_messages, format_position
from signal_engine.notifications.service import _csv, build_channels
from signal_engine.storage.indicator_repository import IndicatorRepository
from signal_engine.storage.position_repository import PositionRepository
from signal_engine.storage.signal_repository import SignalRepository

logger = logging.getLogger(__name__)

DIGEST = "DIGEST"      # stored with position_id 0 and ts = the digest slot number


@dataclass
class WatchReport:
    checked: int = 0
    messages: int = 0
    failed: list[str] = field(default_factory=list)


class PositionWatcher:
    """For every OPEN position: judge the newest candles, save a snapshot, alert on what matters."""

    def __init__(self, positions: PositionRepository, indicators: IndicatorRepository,
                 signals: SignalRepository, channels: list, rules: WatchRules | None = None) -> None:
        self._positions, self._indicators, self._signals = positions, indicators, signals
        self._channels = channels
        s = get_settings()
        self._rules = rules or WatchRules(_csv(s.watch_exit_signals), s.watch_rsi_overbought,
                                          s.watch_near_tp_fraction)

    def watch(self, exchange: str, timeframe: int | None = None, force_digest: bool = False) -> WatchReport:
        s = get_settings()
        timeframe = timeframe or s.timeframe
        tf_seconds, now = timeframe * 60, int(time.time())
        report, results = WatchReport(), []

        for pos in self._positions.list_positions(exchange):
            try:
                results.append((pos, self._check(pos, exchange, timeframe, tf_seconds, now)))
                report.checked += 1
            except Exception:                         # one bad position must not stop the others
                logger.exception("watch failed for position #%s (%s)", pos["id"], pos["symbol"])
                report.failed.append(pos["symbol"])

        if results and self._channels:
            report.messages = self._notify(results, tf_seconds, now, force_digest)
        logger.info("watch done: %d positions, %d messages, %d failed",
                    report.checked, report.messages, len(report.failed))
        return report

    def _check(self, pos: dict, exchange: str, timeframe: int, tf_seconds: int, now: int):
        start = (pos["last_ts"] or pos["opened_at"]) - 2 * tf_seconds      # 2 older rows for the cross checks
        rows = self._indicators.load_window(exchange, pos["symbol"], timeframe, start)
        sell = self._signals.find_since(exchange, pos["symbol"], timeframe,
                                        max(pos["opened_at"], (pos["last_ts"] or 0) + 1), self._rules.exit_signals)
        ev = evaluate_position(pos, rows, sell, self._rules, now, tf_seconds)

        if ev.last_ts is not None:
            self._positions.update_state(
                pos["id"], highest_price=ev.highest_price, last_ts=ev.last_ts,
                tp_hit_ts=ev.tp_hit_ts, sl_hit_ts=ev.sl_hit_ts, trail_hit_ts=ev.trail_hit_ts)
            if not ev.stale:
                self._positions.save_snapshot({
                    "position_id": pos["id"], "ts": ev.last_ts, "close_price": ev.price,
                    "net_pnl": ev.net_pnl, "net_pnl_pct": ev.net_pnl_pct, "rsi_14": ev.rsi,
                    "macd_hist": ev.macd_hist, "events": ",".join(e.kind for e in ev.events)[:200] or None,
                    "created_at": now})
        return ev

    def _notify(self, results: list, tf_seconds: int, now: int, force_digest: bool) -> int:
        s = get_settings()
        slot = now // (max(1, s.watch_digest_every_candles) * tf_seconds)
        ids = [p["id"] for p, _ in results] + [0]
        sent_messages = 0

        for channel in self._channels:
            done = self._positions.sent_keys(ids, channel.name)
            digest_due = force_digest or (0, DIGEST, slot) not in done
            blocks, keys, urgent, symbols = [], [], False, []
            for pos, ev in results:
                new: list[Event] = [e for e in ev.events if (pos["id"], e.kind, e.ts) not in done]
                if not new and not digest_due:
                    continue
                blocks.append(format_position(pos, ev, new, self._rules))
                keys += [(pos["id"], e.kind, e.ts) for e in new]
                urgent |= any(e.urgent for e in new)
                symbols.append(pos["symbol"])
            if not blocks:
                continue
            has_events = bool(keys)
            if digest_due:
                keys.append((0, DIGEST, slot))

            subject = (f"🚨 Position alert: {', '.join(symbols)}" if urgent
                       else f"Position update: {', '.join(symbols)}" if has_events
                       else f"Watchlist update: {len(results)} position(s)")
            try:
                for text in build_messages(blocks, s.timezone, digest=not has_events):
                    channel.send(text, subject=subject)
                    sent_messages += 1
            except Exception:
                logger.exception("%s watch message failed; urgent events will be retried next run", channel.name)
                continue                              # other channels still run, nothing marked as sent
            self._positions.mark_sent(keys, channel.name, now)
        return sent_messages


def build_watcher() -> PositionWatcher | None:
    if not get_settings().watch_enabled:
        return None
    return PositionWatcher(PositionRepository(), IndicatorRepository(), SignalRepository(), build_channels())
