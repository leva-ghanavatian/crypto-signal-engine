import numpy as np
import pandas as pd
import pytest

from signal_engine.domain import position_watch as pw
from signal_engine.domain.trade_plan import net_pnl, plan_trade

T0, TF = 1_700_000_000, 3600


def make_pos(**kw):
    plan = plan_trade(100.0, 10.0, 5.0, 3.0, fee_rate=0.0035)
    pos = dict(id=1, entry_price=100.0, quantity=10.0, fee_rate=0.0035, trail_pct=None,
               tp_price=plan.take_profit_price, sl_price=plan.stop_loss_price,
               break_even_price=plan.break_even_price, opened_at=T0, highest_price=100.0,
               last_ts=None, tp_hit_ts=None, sl_hit_ts=None, trail_hit_ts=None)
    pos.update(kw)
    return pos


def rows(candles, rsi=None, hist=None):
    """candles: list of (high, low, close). First row is the candle BEFORE the purchase."""
    n = len(candles)
    df = pd.DataFrame(candles, columns=["high", "low", "close"])
    df["ts"] = [T0 - TF + i * TF for i in range(n)]
    df["rsi_14"] = np.nan if rsi is None else rsi
    df["macd_hist"] = np.nan if hist is None else hist
    return df


def run(pos, df, sells=(), now=None):
    if now is None:
        now = int(df["ts"].iloc[-1]) + TF + 120
    return pw.evaluate_position(pos, df, list(sells), pw.WatchRules(), now, TF)


def kinds(ev):
    return {e.kind for e in ev.events}


def test_net_pnl_matches_the_plan():
    plan = plan_trade(100.0, 10.0, 5.0, 3.0, fee_rate=0.0035)
    assert net_pnl(100.0, 10.0, plan.take_profit_price, 0.0035)[0] == pytest.approx(plan.net_profit)
    assert net_pnl(100.0, 10.0, plan.stop_loss_price, 0.0035)[0] == pytest.approx(-plan.net_loss)


def test_quiet_market_has_no_events_but_reports_pnl():
    ev = run(make_pos(), rows([(101, 99, 100), (101, 99, 100.5), (101, 99.5, 100.2)]))
    assert ev.events == [] and ev.price == 100.2 and not ev.stale
    assert ev.net_pnl_pct == pytest.approx(net_pnl(100, 10, 100.2, 0.0035)[1])


def test_take_profit_touched_inside_a_candle_even_if_close_is_lower():
    ev = run(make_pos(), rows([(101, 99, 100), (106, 100, 101), (102, 100, 101)]))
    assert ev.tp_hit_ts == T0 and pw.TP_REACHED in kinds(ev)
    assert next(e for e in ev.events if e.kind == pw.TP_REACHED).urgent


def test_stop_loss_touched_and_candle_before_purchase_is_ignored():
    pre_purchase_crash = (100, 50, 100)                       # opened before the buy: must not count
    ev = run(make_pos(), rows([pre_purchase_crash, (101, 99, 100)]))
    assert ev.sl_hit_ts is None and ev.events == []
    ev = run(make_pos(), rows([pre_purchase_crash, (101, 96, 97)]))
    assert ev.sl_hit_ts == T0 and pw.SL_REACHED in kinds(ev)


def test_hits_are_remembered_so_an_old_hit_is_not_rescanned_or_lost():
    pos = make_pos(tp_hit_ts=T0, last_ts=T0, highest_price=106)
    ev = run(pos, rows([(100, 99, 100), (106, 100, 101), (102, 100, 101)]))
    assert ev.tp_hit_ts == T0 and pw.TP_REACHED in kinds(ev)


def test_trailing_stop_only_after_break_even_and_uses_previous_peak():
    pos = make_pos(trail_pct=2.0)
    ev = run(pos, rows([(100, 99, 100), (104, 101, 103), (104, 101.5, 102.5), (103, 101.8, 102)]))
    assert ev.highest_price == 104 and ev.trail_hit_ts is not None   # 104*0.98 = 101.92 > 101.8
    assert pw.TRAILING_STOP in kinds(ev)
    below_be = run(pos, rows([(100, 99, 100), (100.2, 97.9, 98.5)]))   # never reached break-even: SL handles it
    assert below_be.trail_hit_ts is None


def test_near_take_profit_fires_once_and_not_after_the_target_is_hit():
    ev = run(make_pos(), rows([(100, 99, 100), (104.5, 100, 104.2)]))
    assert pw.NEAR_TP in kinds(ev) and pw.TP_REACHED not in kinds(ev)
    ev = run(make_pos(), rows([(100, 99, 100), (106, 100, 104.2)]))
    assert pw.NEAR_TP not in kinds(ev)


def test_rsi_and_macd_fire_on_the_cross_not_while_the_level_persists():
    df = rows([(101, 99, 100)] * 4, rsi=[60, 69, 71, 72], hist=[1, 1, -0.5, -0.6])
    first = run(make_pos(), df.iloc[:3])
    assert {pw.RSI_OVERBOUGHT, pw.MACD_BEARISH} <= kinds(first)
    later = run(make_pos(), df)                                   # still overbought / negative: no new cross
    assert not ({pw.RSI_OVERBOUGHT, pw.MACD_BEARISH} & kinds(later))


def test_sell_signal_event_names_the_strategies_of_the_newest_candle():
    sells = [{"ts": T0, "strategy": "old", "signal": "SELL"},
             {"ts": T0 + TF, "strategy": "composite", "signal": "STRONG_SELL"},
             {"ts": T0 + TF, "strategy": "macd", "signal": "SELL"}]
    ev = run(make_pos(), rows([(101, 99, 100)] * 3), sells)
    e = next(e for e in ev.events if e.kind == pw.SELL_SIGNAL)
    assert e.ts == T0 + TF and "composite: STRONG_SELL" in e.detail and "old" not in e.detail


def test_old_data_is_reported_stale_and_never_judged():
    df = rows([(101, 99, 100), (106, 100, 101)])
    ev = run(make_pos(), df, now=int(df["ts"].iloc[-1]) + 10 * TF)
    assert ev.stale and ev.events == []


def test_no_rows_means_stale_without_crashing():
    ev = run(make_pos(), rows([]).iloc[0:0], now=T0)
    assert ev.stale and ev.price is None
