"""Telegram/email text for the position watcher (HTML, same style as the signal alerts)."""
import html
from datetime import datetime
from zoneinfo import ZoneInfo

from signal_engine.domain import position_watch as pw
from signal_engine.domain.position_watch import Evaluation, Event

TELEGRAM_LIMIT = 3800          # Telegram rejects messages over 4096 characters


def _fmt(price: float) -> str:
    return f"{price:,.0f}" if price >= 100 else f"{price:.8f}".rstrip("0").rstrip(".")


def _signed(x: float) -> str:
    return f"{x:+,.0f}" if abs(x) >= 100 else f"{x:+.4f}"


def _event_line(e: Event, pos: dict, ev: Evaluation, rules: pw.WatchRules) -> str:
    if e.kind == pw.TP_REACHED:
        return f"🎯 <b>Take-profit reached</b> (target <code>{_fmt(pos['tp_price'])}</code>): time to consider selling"
    if e.kind == pw.SL_REACHED:
        return f"🛑 <b>Stop-loss touched</b> (stop <code>{_fmt(pos['sl_price'])}</code>): time to consider cutting the loss"
    if e.kind == pw.TRAILING_STOP:
        return (f"📉 <b>Trailing stop hit</b>: price fell {pos['trail_pct']:g}% from the peak "
                f"<code>{_fmt(ev.highest_price)}</code>")
    if e.kind == pw.NEAR_TP:
        return f"🔔 Price is {rules.near_tp_fraction:.0%}+ of the way to take-profit"
    if e.kind == pw.SELL_SIGNAL:
        return f"🔴 Sell signal: {html.escape(e.detail)}"
    if e.kind == pw.RSI_OVERBOUGHT:
        return f"🌡️ RSI crossed above {rules.rsi_overbought:g} (overbought)"
    if e.kind == pw.MACD_BEARISH:
        return "↘️ MACD histogram turned negative (momentum fading)"
    return html.escape(e.kind)


def format_position(pos: dict, ev: Evaluation, new_events: list[Event], rules: pw.WatchRules,
                    currency: str = "Toman") -> str:
    head = f"<b>{html.escape(pos['symbol'])}</b>  #{pos['id']}"
    if ev.price is None:
        return (f"⚠️ {head}\nNo candles stored for this symbol. Add it to configs/symbols.yaml "
                "and run seed-symbols.")
    if ev.stale:
        return (f"⚠️ {head}\nNo fresh candle (last one is old). Is it active in symbols.yaml? "
                "Nothing can be judged until data flows again.")

    icon = "🟢" if ev.net_pnl >= 0 else "🔴"
    lines = [
        f"{icon} {head}",
        f"Price: <code>{_fmt(ev.price)}</code>   Entry: <code>{_fmt(pos['entry_price'])}</code>"
        f"   Qty: <code>{pos['quantity']:,.8g}</code>",
        f"P/L after fees: <b>{ev.net_pnl_pct:+.2%}</b> ({_signed(ev.net_pnl)} {currency})",
        f"🎯 TP <code>{_fmt(pos['tp_price'])}</code> ({pos['tp_price'] / ev.price - 1:+.2%} to go)   "
        f"🛑 SL <code>{_fmt(pos['sl_price'])}</code> ({ev.price / pos['sl_price'] - 1:+.2%} buffer)",
        f"⚖️ Break-even <code>{_fmt(pos['break_even_price'])}</code>   "
        f"Peak <code>{_fmt(ev.highest_price)}</code> ({ev.price / ev.highest_price - 1:+.2%} from peak)",
        f"📐 Planned: {_signed(pos['expected_net_profit'])} at TP | {_signed(-pos['expected_net_loss'])} at SL {currency}",
    ]
    ind = []
    if ev.rsi is not None:
        ind.append(f"RSI {ev.rsi:.0f}")
    if ev.macd_hist is not None:
        ind.append(f"MACD hist {ev.macd_hist:+.4g}")
    if ind:
        lines.append("📊 " + " · ".join(ind))
    lines += [_event_line(e, pos, ev, rules) for e in new_events]
    return "\n".join(lines)


def build_messages(blocks: list[str], tz: str, digest: bool, limit: int = TELEGRAM_LIMIT) -> list[str]:
    """Join position blocks into as few messages as fit under the Telegram length limit."""
    now = datetime.now(ZoneInfo(tz)).strftime("%Y-%m-%d %H:%M")
    title = f"👀 <b>Watchlist update</b> ({now} {tz})" if digest else f"🚨 <b>Position alert</b> ({now} {tz})"
    footer = "<i>Automated watch, not financial advice.</i>"
    messages, current = [], title
    for block in blocks:
        if len(current) + len(block) + 2 + len(footer) > limit and current != title:
            messages.append(current + "\n\n" + footer)
            current = title
        current += "\n\n" + block
    messages.append(current + "\n\n" + footer)
    return messages
