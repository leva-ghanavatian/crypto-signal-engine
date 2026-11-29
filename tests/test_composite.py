import numpy as np
import pytest

from signal_engine.strategies.composite import CompositeStrategy, Thresholds
from signal_engine.strategies.registry import load_strategies

WEIGHTS = {"rsi": 2, "rsi_ema": 1.5, "macd": 2.5, "bollinger": 2, "momentum": 3, "trend": 2, "price_action": 1.5}

# The textbook bearish candle the OLD engine scored 64/100 (one point from BUY).
BEARISH = [
    {"open": 102, "high": 104, "low": 101, "close": 103, "rsi_14": 86, "rsi_ema_10": 84,
     "macd": 1.2, "macd_signal": 1.0, "macd_hist": 0.2, "price_change_1": 0.5},
    {"open": 102, "high": 102.5, "low": 99.5, "close": 99.9, "rsi_14": 83, "rsi_ema_10": 84.5,
     "macd": 0.9, "macd_signal": 1.0, "macd_hist": -0.1,
     "bb_lower": 90, "bb_middle": 94, "bb_upper": 98,
     "price_change_1": -3.0, "momentum_acceleration": -3.5, "roc_10": -4.0,
     "adx_14": 40, "dmp_14": 12, "dmn_14": 35},
]
# Its mirror image.
BULLISH = [
    {"open": 103, "high": 104, "low": 100, "close": 101, "rsi_14": 14, "rsi_ema_10": 16,
     "macd": -1.2, "macd_signal": -1.0, "macd_hist": -0.2, "price_change_1": -0.5},
    {"open": 100.5, "high": 104, "low": 100, "close": 103.5, "rsi_14": 17, "rsi_ema_10": 15.5,
     "macd": -0.9, "macd_signal": -1.0, "macd_hist": 0.1,
     "bb_lower": 105, "bb_middle": 110, "bb_upper": 115,
     "price_change_1": 3.0, "momentum_acceleration": 3.5, "roc_10": 4.0,
     "adx_14": 40, "dmp_14": 35, "dmn_14": 12},
]


def strategy(**kw):
    return CompositeStrategy("composite", "1", WEIGHTS, **kw)


def test_bearish_setup_is_a_strong_sell_not_a_near_buy(make_frame):
    out = strategy(min_weight_coverage=1.0).evaluate(make_frame(BEARISH))
    last = out.iloc[-1]
    assert last["signal"] == "STRONG_SELL"
    assert last["score"] < -0.5


def test_bullish_mirror_is_a_buy(make_frame):
    out = strategy(min_weight_coverage=1.0).evaluate(make_frame(BULLISH))
    assert out.iloc[-1]["signal"] in ("BUY", "STRONG_BUY")
    assert out.iloc[-1]["score"] > 0.5


def test_score_is_bounded_and_details_are_json(make_frame):
    import json
    out = strategy(min_weight_coverage=1.0).evaluate(make_frame(BEARISH))
    assert out["score"].between(-1, 1).all()
    details = json.loads(out.iloc[-1]["details"])
    assert set(details) == set(WEIGHTS) and details["macd"] < 0 and details["rsi"] < 0


def test_rows_still_warming_up_are_not_scored(make_frame):
    sparse = make_frame([{"close": 100.0, "open": 100.0, "high": 101.0, "low": 99.0, "rsi_14": 25.0}])
    assert strategy().evaluate(sparse).empty                  # 1 of 7 rules available < 80% coverage
    assert not strategy(min_weight_coverage=0.1).evaluate(sparse).empty


def test_incremental_equals_full_history(make_frame):
    rng = np.random.default_rng(11)
    n = 120
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    rows = [{"open": close[i] - .2, "high": close[i] + .5, "low": close[i] - .5, "close": close[i],
             "rsi_14": rng.uniform(10, 90), "rsi_ema_10": rng.uniform(10, 90),
             "macd": rng.normal(), "macd_signal": rng.normal(), "macd_hist": rng.normal(),
             "bb_lower": close[i] - 2, "bb_middle": close[i], "bb_upper": close[i] + 2,
             "price_change_1": rng.normal(0, 2), "momentum_acceleration": rng.normal(),
             "roc_10": rng.normal(0, 3), "adx_14": rng.uniform(5, 60),
             "dmp_14": rng.uniform(5, 40), "dmn_14": rng.uniform(5, 40)} for i in range(n)]
    df = make_frame(rows)
    s = strategy()
    full = s.evaluate(df)
    cut = df["ts"].iloc[80]
    window = df[df["ts"] >= cut - s.lookback_rows * 3600]       # what the service would load
    part = s.evaluate(window)
    a = full[full["ts"] > cut].reset_index(drop=True)
    b = part[part["ts"] > cut].reset_index(drop=True)
    assert len(a) == len(b) > 0
    assert (a["signal"] == b["signal"]).all() and np.allclose(a["score"], b["score"])


def test_config_is_validated():
    with pytest.raises(ValueError):
        CompositeStrategy("x", "1", {"nonexistent_rule": 1})
    with pytest.raises(ValueError):
        CompositeStrategy("x", "1", {"rsi": 0})


def test_default_config_loads():
    strategies = load_strategies()
    assert [(s.name, s.version) for s in strategies] == [("composite", "1")]
    assert isinstance(strategies[0].thresholds, Thresholds)