"""Pure watch logic for ONE open position: no I/O, no printing.

Feed it the position row, the newest indicator rows and any fresh sell signals;
it returns the updated state plus the events worth telling the user about.
"""
from dataclasses import dataclass, field

import pandas as pd

from signal_engine.domain.trade_plan import net_pnl

TP_REACHED = "TP_REACHED"
SL_REACHED = "SL_REACHED"
TRAILING_STOP = "TRAILING_STOP"
NEAR_TP = "NEAR_TP"
SELL_SIGNAL = "SELL_SIGNAL"
RSI_OVERBOUGHT = "RSI_OVERBOUGHT"
MACD_BEARISH = "MACD_BEARISH"


@dataclass(frozen=True)
class WatchRules:
    exit_signals: tuple[str, ...] = ("SELL", "STRONG_SELL")
    rsi_overbought: float = 70.0
    near_tp_fraction: float = 0.8        # alert once price is this far (0..1) from entry to take-profit


@dataclass(frozen=True)
class Event:
    kind: str
    ts: int                  # candle that triggered it; 0 = reported once per position
    urgent: bool = False     # take-profit / stop-loss / trailing stop: "act now" class
    detail: str = ""


@dataclass
class Evaluation:
    price: float | None
    last_ts: int | None              # open time of the newest candle seen (None = no data at all)
    highest_price: float
    tp_hit_ts: int | None
    sl_hit_ts: int | None
    trail_hit_ts: int | None
    net_pnl: float | None
    net_pnl_pct: float | None        # fraction: 0.021 = +2.1%
    rsi: float | None
    macd_hist: float | None
    stale: bool                      # no fresh candle: the symbol is probably not being ingested
    events: list[Event] = field(default_factory=list)


def _num(x) -> float | None:
    return None if x is None or pd.isna(x) else float(x)


def evaluate_position(pos: dict, rows: pd.DataFrame, sell_signals: list[dict], rules: WatchRules,
                      now_ts: int, tf_seconds: int) -> Evaluation:
    """pos: a positions row. rows: indicator rows, ascending ts, ending at the newest candle and
    including the 2 rows before the first unprocessed one. sell_signals: only those newer than pos['last_ts']."""
    highest = pos["highest_price"] or pos["entry_price"]
    tp_hit, sl_hit, trail_hit = pos["tp_hit_ts"], pos["sl_hit_ts"], pos["trail_hit_ts"]

    if rows.empty:
        return Evaluation(None, None, highest, tp_hit, sl_hit, trail_hit, None, None, None, None, stale=True)

    # --- scan every NEW candle that opened after the purchase, in time order
    seen = pos["last_ts"] or 0
    for r in rows[(rows["ts"] >= pos["opened_at"]) & (rows["ts"] > seen)].itertuples(index=False):
        ts = int(r.ts)
        if sl_hit is None and r.low <= pos["sl_price"]:        # stop checked first, like the backtest
            sl_hit = ts
        if tp_hit is None and r.high >= pos["tp_price"]:
            tp_hit = ts
        if pos["trail_pct"] and trail_hit is None and highest >= pos["break_even_price"]:
            if r.low <= highest * (1 - pos["trail_pct"] / 100):    # uses the peak BEFORE this candle
                trail_hit = ts
        highest = max(highest, float(r.high))

    last = rows.iloc[-1]
    prev = rows.iloc[-2] if len(rows) > 1 else None
    price, last_ts = float(last["close"]), int(last["ts"])
    pnl, pnl_pct = net_pnl(pos["entry_price"], pos["quantity"], price, pos["fee_rate"])
    rsi, hist = _num(last["rsi_14"]), _num(last["macd_hist"])
    stale = now_ts - (last_ts + tf_seconds) > 2 * tf_seconds

    ev = Evaluation(price, last_ts, highest, tp_hit, sl_hit, trail_hit, pnl, pnl_pct, rsi, hist, stale)
    if stale:
        return ev                      # decisions on old data would be misleading

    events = ev.events
    if tp_hit is not None:
        events.append(Event(TP_REACHED, 0, urgent=True))
    if sl_hit is not None:
        events.append(Event(SL_REACHED, 0, urgent=True))
    if trail_hit is not None:
        events.append(Event(TRAILING_STOP, 0, urgent=True))

    span = pos["tp_price"] - pos["entry_price"]
    if tp_hit is None and span > 0 and (price - pos["entry_price"]) / span >= rules.near_tp_fraction:
        events.append(Event(NEAR_TP, 0))

    if sell_signals:
        newest = max(s["ts"] for s in sell_signals)
        detail = ", ".join(f"{s['strategy']}: {s['signal']}" for s in sell_signals if s["ts"] == newest)
        events.append(Event(SELL_SIGNAL, int(newest), detail=detail))

    # edge-triggered (a CROSS, not a level) so they fire once instead of every hour
    if prev is not None:
        prev_rsi, prev_hist = _num(prev["rsi_14"]), _num(prev["macd_hist"])
        if rsi is not None and prev_rsi is not None and prev_rsi < rules.rsi_overbought <= rsi:
            events.append(Event(RSI_OVERBOUGHT, last_ts))
        if hist is not None and prev_hist is not None and prev_hist > 0 >= hist:
            events.append(Event(MACD_BEARISH, last_ts))
    return ev
