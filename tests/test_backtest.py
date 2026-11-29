import numpy as np
import pandas as pd
import pytest

from signal_engine.backtest.engine import (BacktestParams, breakdown, edge_vs_baseline, simulate,
                                           summarize)

T0, TF = 1_700_000_000, 3600


def bars(rows, start=T0, step=TF):
    """rows: (open, high, low, close) tuples -> candle frame with consecutive hourly timestamps."""
    return pd.DataFrame([{"ts": start + i * step, "open": o, "high": h, "low": l, "close": c}
                         for i, (o, h, l, c) in enumerate(rows)])


def sigs(candles, labels):
    """labels: {candle_index: 'BUY'|'SELL'|...}"""
    return pd.DataFrame([{"ts": int(candles["ts"].iloc[i]), "signal": s, "score": 0.5} for i, s in labels.items()],
                        columns=["ts", "signal", "score"])


def params(**kw):
    base = dict(take_profit_pct=3, stop_loss_pct=3, max_hold_candles=10, fee_rate=0.0, slippage_bps=0.0,
                exit_signals=())
    return BacktestParams(**{**base, **kw})


FLAT = (100, 100, 100, 100)


def test_entry_is_the_next_candles_open_not_the_signal_candles_close():
    c = bars([(100, 100, 100, 100), (101, 101.5, 100.5, 101), (101, 105, 100.5, 104)])
    t = simulate("X", c, sigs(c, {0: "BUY"}), params()).iloc[0]
    assert t["entry_price"] == 101 and t["entry_ts"] == c["ts"].iloc[1] and t["signal_ts"] == c["ts"].iloc[0]


def test_take_profit_fills_at_the_target_price():
    c = bars([FLAT, (100, 101, 99.5, 100.5), (100.5, 104, 100, 103.5)])
    t = simulate("X", c, sigs(c, {0: "BUY"}), params()).iloc[0]
    assert t["exit_reason"] == "take_profit" and t["exit_price"] == pytest.approx(103)
    assert t["net_return"] == pytest.approx(0.03)


def test_stop_wins_when_stop_and_target_are_both_touched_in_one_candle():
    c = bars([FLAT, (100, 104, 96, 100)])                   # range covers both +3% and -3%
    t = simulate("X", c, sigs(c, {0: "BUY"}), params()).iloc[0]
    assert t["exit_reason"] == "stop_loss" and t["net_return"] == pytest.approx(-0.03)


def test_gap_through_the_stop_fills_at_the_worse_open():
    c = bars([FLAT, (100, 100.5, 99.5, 100), (95, 96, 94, 95)])
    t = simulate("X", c, sigs(c, {0: "BUY"}), params()).iloc[0]
    assert t["exit_reason"] == "stop_loss" and t["exit_price"] == 95        # not the 97 stop level
    assert t["net_return"] == pytest.approx(-0.05)


def test_gap_through_the_target_fills_at_the_better_open():
    c = bars([FLAT, (100, 100.5, 99.5, 100), (108, 109, 107, 108)])
    t = simulate("X", c, sigs(c, {0: "BUY"}), params()).iloc[0]
    assert t["exit_reason"] == "take_profit" and t["exit_price"] == 108


def test_time_stop_exits_at_the_close_of_the_last_allowed_candle():
    c = bars([FLAT] + [(100, 100.5, 99.5, 100.2)] * 6)
    t = simulate("X", c, sigs(c, {0: "BUY"}), params(max_hold_candles=3)).iloc[0]
    assert t["exit_reason"] == "time_stop" and t["candles_held"] == 3 and t["exit_ts"] == c["ts"].iloc[3]


def test_data_ending_mid_trade_is_flagged_not_hidden():
    c = bars([FLAT, (100, 100.5, 99.5, 100.2), (100.2, 100.6, 99.8, 100.4)])
    t = simulate("X", c, sigs(c, {0: "BUY"}), params()).iloc[0]
    assert t["exit_reason"] == "end_of_data"


def test_opposite_signal_exits_at_the_next_open():
    c = bars([FLAT, (100, 100.5, 99.5, 100), (100, 100.5, 99.5, 100), (101, 101.5, 100.5, 101)])
    t = simulate("X", c, sigs(c, {0: "BUY", 2: "SELL"}), params(exit_signals=("SELL",))).iloc[0]
    assert t["exit_reason"] == "signal_exit" and t["exit_price"] == 101 and t["exit_ts"] == c["ts"].iloc[3]


def test_one_position_at_a_time():
    c = bars([FLAT, (100, 100.5, 99.5, 100), (100, 100.5, 99.5, 100), (100, 104, 100, 103)])
    out = simulate("X", c, sigs(c, {0: "BUY", 1: "BUY", 2: "BUY"}), params())
    assert len(out) == 1                                     # signals 1 and 2 arrive while already in the trade


def test_fees_and_slippage_are_charged():
    c = bars([FLAT, (100, 101, 99.5, 100.5), (100.5, 104, 100, 103.5)])
    p = params(fee_rate=0.0035, slippage_bps=5)
    t = simulate("X", c, sigs(c, {0: "BUY"}), p).iloc[0]
    entry = 100 * (1 + 0.0005)                               # market entry pays slippage
    target = entry * 1.03                                    # target is measured from the actual fill
    expected = target * (1 - 0.0035) / (entry * (1 + 0.0035)) - 1   # limit-style target: no slippage
    assert t["entry_price"] == pytest.approx(entry) and t["exit_price"] == pytest.approx(target)
    assert t["net_return"] == pytest.approx(expected)
    assert t["gross_return"] == pytest.approx(0.03) and t["net_return"] < t["gross_return"]


def test_no_trade_is_built_across_missing_candles():
    c = bars([FLAT, (100, 100.5, 99.5, 100)])
    c.loc[1, "ts"] += TF                                     # hole between signal candle and entry candle
    assert simulate("X", c, sigs(c, {0: "BUY"}), params()).empty
    c2 = bars([FLAT, (100, 100.5, 99.5, 100), (100, 100.5, 99.5, 100), (100, 100.5, 99.5, 100)])
    c2.loc[3, "ts"] += 5 * TF                                # hole while in the trade
    assert simulate("X", c2, sigs(c2, {0: "BUY"}), params()).iloc[0]["exit_reason"] == "data_gap"


def test_baseline_ignores_signals_and_trades_whenever_flat():
    c = bars([FLAT] + [(100, 104, 100, 103)] * 5)
    assert simulate("X", c, sigs(c, {}), params()).empty
    assert len(simulate("X", c, sigs(c, {}), params(), baseline=True)) > 1


def test_results_do_not_depend_on_the_future():
    rng = np.random.default_rng(4)
    n = 400
    close = 100 * np.exp(np.cumsum(rng.normal(0, .01, n)))
    c = pd.DataFrame({"ts": T0 + np.arange(n) * TF, "open": np.r_[close[0], close[:-1]],
                      "high": close * 1.004, "low": close * .996, "close": close})
    labels = {i: rng.choice(["BUY", "SELL", "NEUTRAL"], p=[.15, .15, .7]) for i in range(n)}
    p = params(exit_signals=("SELL",), max_hold_candles=12, fee_rate=0.002, slippage_bps=5)
    full = simulate("X", c, sigs(c, labels), p)
    cut = 250
    part = simulate("X", c.iloc[:cut], sigs(c, labels), p)
    horizon = c["ts"].iloc[cut - 3]                          # trades finished safely before the cut
    a = full[full["exit_ts"] <= horizon].reset_index(drop=True)
    b = part[part["exit_ts"] <= horizon].reset_index(drop=True)
    assert len(a) == len(b) > 5
    pd.testing.assert_frame_equal(a, b)


def test_summary_statistics():
    t = pd.DataFrame({"net_return": [0.03, -0.01, 0.02, -0.04], "exit_ts": [1, 2, 3, 4], "candles_held": [2, 4, 6, 8]})
    s = summarize(t)
    assert s["trades"] == 4 and s["win_rate"] == 0.5 and s["mean_return"] == pytest.approx(0.0)
    assert s["profit_factor"] == pytest.approx(1.0)
    assert s["max_drawdown"] == pytest.approx(0.04)         # equity .03,.02,.04,.00 -> peak .04 to trough .00
    assert s["avg_candles_held"] == 5
    assert summarize(pd.DataFrame(columns=["net_return"])) == {"trades": 0}


def test_breakdown_and_edge():
    t = pd.DataFrame({"exit_reason": ["take_profit", "stop_loss", "take_profit"], "net_return": [.03, -.03, .02]})
    b = breakdown(t, "exit_reason")
    assert b.loc["take_profit", "trades"] == 2 and b.loc["stop_loss", "win_rate"] == 0
    e = edge_vs_baseline({"trades": 100, "mean_return": .01, "se": .002}, {"trades": 100, "mean_return": 0.0, "se": .002})
    assert e["edge"] == pytest.approx(.01) and e["t_stat"] == pytest.approx(.01 / np.sqrt(8e-6))
    assert np.isnan(edge_vs_baseline({"trades": 1}, {"trades": 5, "mean_return": 0, "se": 1})["edge"])


@pytest.mark.parametrize("kw", [dict(take_profit_pct=0), dict(stop_loss_pct=100), dict(max_hold_candles=0),
                                dict(fee_rate=1), dict(slippage_bps=-1)])
def test_invalid_parameters_raise(kw):
    with pytest.raises(ValueError):
        BacktestParams(**kw)