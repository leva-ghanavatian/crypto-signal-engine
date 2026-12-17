import html
import logging
import time
from datetime import datetime
from itertools import groupby
from zoneinfo import ZoneInfo

from signal_engine.config.settings import get_settings
from signal_engine.domain.trade_plan import plan_trade
from signal_engine.notifications.email import EmailNotifier
from signal_engine.notifications.telegram import TelegramNotifier
from signal_engine.storage.notification_repository import NotificationRepository
from signal_engine.config.alert_rules import load_alert_rules
from signal_engine.domain.alert_rules import AlertRule

logger = logging.getLogger(__name__)


def _csv(text: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in text.split(",") if x.strip())


def _fmt(price: float) -> str:
    return f"{price:,.0f}" if price >= 100 else f"{price:.8f}".rstrip("0").rstrip(".")


class SignalNotifier:
   
    def __init__(self, repo: NotificationRepository, channels: list, rules: list[AlertRule]) -> None:
        self._repo, self._channels, self._rules = repo, channels, rules    

    def notify_new(self, exchange: str, timeframe: int | None = None) -> int:
        """One message per (symbol, candle) per channel. Returns how many messages went out."""
        timeframe = timeframe or get_settings().timeframe
        now = int(time.time())

        total = 0
        for channel in self._channels:
            pending = self._pending(exchange, timeframe, channel.name, now)
            for (ts, symbol), group in groupby(pending, key=lambda r: (r["ts"], r["symbol"])):
                rows = list(group)
                try:
                    channel.send(self._format(symbol, ts, timeframe, rows),
                                 subject=self._subject(symbol, rows))
                except Exception:
                    logger.exception("%s send failed; will retry on the next run while still fresh",
                                     channel.name)
                    break                       # this channel is down; the others still run
                self._repo.mark_sent(rows, channel.name, int(time.time()))
                total += 1
                time.sleep(0.1)
        logger.info("notifications sent: %d", total)
        return total
    
    def _pending(self, exchange: str, timeframe: int, channel: str, now: int) -> list[dict]:
        """Signals every rule wants sent now: fresh (rule.max_age_candles) and not yet sent on `channel`."""
        grace_seconds = timeframe * 60
        return self._collect(
            exchange,
            timeframe,
            channel,
            lambda rule: now - (rule.max_age_candles + 1) * timeframe * 60 - grace_seconds,
        )

    def preview(self, exchange: str, timeframe: int, hours: int) -> list[dict]:
        """What the rules select over the last `hours`, newest first. Ignores what was already sent
        and the freshness cap, and sends nothing: for tuning thresholds against real data."""
        now = int(time.time())
        rows = self._collect(exchange, timeframe, "__preview__", lambda rule: now - hours * 3600)
        return sorted(rows, key=lambda r: (r["ts"], r["symbol"], r["strategy"]), reverse=True)

    def _collect(self, exchange: str, timeframe: int, channel: str, since_for) -> list[dict]:
        """Run every alert rule against the database; a signal matching several rules is kept once."""
        found: dict[tuple, dict] = {}
        for rule in self._rules:
            rows = self._repo.find_pending(exchange, timeframe, rule, since_for(rule), channel)
            logger.info("alert rule %r (%s): %d matching", rule.name, channel, len(rows))
            for r in rows:
                found.setdefault((r["symbol"], r["ts"], r["strategy"], r["strategy_version"]),
                                 {**r, "rule": rule.name})
        return sorted(found.values(), key=lambda r: (r["ts"], r["symbol"], r["strategy"]))

    @staticmethod
    def _subject(symbol: str, rows: list[dict]) -> str:
        labels = ", ".join(sorted({r["signal"] for r in rows}))
        return f"BUY signal: {symbol} ({labels})"

    @staticmethod
    def _format(symbol: str, ts: int, timeframe: int, rows: list[dict]) -> str:
        s = get_settings()
        closed = datetime.fromtimestamp(ts + timeframe * 60, ZoneInfo(s.timezone)).strftime("%Y-%m-%d %H:%M")
        price = next((r["close"] for r in rows if r["close"] is not None), None)

        lines = [f"🟢 <b>BUY signal: {html.escape(symbol)}</b>"]
        if len(rows) > 1:
            lines.append(f"✅ {len(rows)} strategies agree")
        lines.append(f"Candle closed: {closed} ({s.timezone}, {timeframe}m)")
        if price is not None:
            lines.append(f"Price: <code>{_fmt(price)}</code>")
        lines.append("")
        for r in rows:
            lines.append(f"• {html.escape(r['strategy'])} v{html.escape(r['strategy_version'])}: "
                         f"<b>{html.escape(r['signal'])}</b> (score {r['score']:+.2f})")
        if price is not None:
            plan = plan_trade(price, 1.0, s.notify_tp_pct, s.notify_sl_pct, fee_rate=s.trading_fee_rate)
            lines += ["",
                      f"🎯 TP +{s.notify_tp_pct:g}%: <code>{_fmt(plan.take_profit_price)}</code>",
                      f"🛑 SL -{s.notify_sl_pct:g}%: <code>{_fmt(plan.stop_loss_price)}</code>",
                      f"⚖️ Break-even after fees: <code>{_fmt(plan.break_even_price)}</code>"]
        lines += ["", "<i>Automated signal, not financial advice.</i>"]
        return "\n".join(lines)


def build_telegram() -> TelegramNotifier:
    s = get_settings()
    return TelegramNotifier(s.telegram_bot_token, s.telegram_chat_id, proxy=s.telegram_proxy)


def build_email() -> EmailNotifier:
    s = get_settings()
    return EmailNotifier(s.gmail_user, s.gmail_app_password, s.email_to,
                         host=s.smtp_host, port=s.smtp_port)


def build_channels() -> list:
    s = get_settings()
    channels = []
    if s.telegram_enabled:
        channels.append(build_telegram())
    if s.email_enabled:
        channels.append(build_email())
    return channels


def build_notifier() -> SignalNotifier | None:
    channels = build_channels()
    return SignalNotifier(NotificationRepository(), channels, load_alert_rules()) if channels else None