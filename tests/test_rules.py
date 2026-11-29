import numpy as np
import pandas as pd
import pytest

from signal_engine.strategies import rules


def one(rule, make_frame, rows):
    """Score of the LAST row."""
    return rule(make_frame(rows)).iloc[-1]


def test_rsi_is_contrarian_and_symmetric(make_frame):
    oversold = one(rules.rsi_level, make_frame, [{"rsi_14": 25.0}])
    overbought = one(rules.rsi_level, make_frame, [{"rsi_14": 75.0}])
    assert oversold > 0 > overbought                      # the old engine scored BOTH as "strong"
    assert oversold == pytest.approx(-overbought)
    assert one(rules.rsi_level, make_frame, [{"rsi_14": 50.0}]) == 0
    assert one(rules.rsi_level, make_frame, [{"rsi_14": 45.0}]) == 0       # dead zone 40-60
    assert one(rules.rsi_level, make_frame, [{"rsi_14": 30.0}]) == pytest.approx(1.0)
    assert one(rules.rsi_level, make_frame, [{"rsi_14": 70.0}]) == pytest.approx(-1.0)


def test_rsi_missing_data_is_nan_not_neutral(make_frame):
    assert np.isnan(one(rules.rsi_level, make_frame, [{"rsi_14": np.nan}]))


def test_rsi_ema_crossovers(make_frame):
    up = one(rules.rsi_ema_cross, make_frame, [{"rsi_14": 40, "rsi_ema_10": 45}, {"rsi_14": 47, "rsi_ema_10": 45}])
    down = one(rules.rsi_ema_cross, make_frame, [{"rsi_14": 50, "rsi_ema_10": 45}, {"rsi_14": 43, "rsi_ema_10": 45}])
    aligned = one(rules.rsi_ema_cross, make_frame, [{"rsi_14": 50, "rsi_ema_10": 45}, {"rsi_14": 52, "rsi_ema_10": 45}])
    assert up > 0 > down
    assert up > aligned > 0                                # a fresh cross outweighs plain alignment


def test_macd_direction(make_frame):
    bull_x = one(rules.macd, make_frame, [{"macd": -1.2, "macd_signal": -1.0, "macd_hist": -0.2},
                                          {"macd": -0.9, "macd_signal": -1.0, "macd_hist": 0.1}])
    bear_x = one(rules.macd, make_frame, [{"macd": 1.2, "macd_signal": 1.0, "macd_hist": 0.2},
                                          {"macd": 0.9, "macd_signal": 1.0, "macd_hist": -0.1}])
    assert bull_x > 0 > bear_x                             # old: both were strength 85, i.e. both "bullish"
    assert bull_x == pytest.approx(-bear_x)
    bearish = one(rules.macd, make_frame, [{"macd": 0.5, "macd_signal": 1.0, "macd_hist": -0.5}] * 2)
    assert bearish < 0


def test_bollinger_direction(make_frame):
    bands = {"bb_lower": 90.0, "bb_middle": 95.0, "bb_upper": 100.0}
    below = one(rules.bollinger, make_frame, [{**bands, "close": 88.0}])
    above = one(rules.bollinger, make_frame, [{**bands, "close": 102.0}])
    middle = one(rules.bollinger, make_frame, [{**bands, "close": 95.0}])
    assert below > 0.6 and above < -0.6                    # old: upper-band touch ADDED to the buy score
    assert middle == 0


def test_momentum_falling_price_is_bearish(make_frame):
    fall = one(rules.momentum, make_frame, [{"price_change_1": -3.0}])
    rise = one(rules.momentum, make_frame, [{"price_change_1": 3.0}])
    assert fall < 0 < rise                                 # old: a -3% drop scored 60/100, above neutral
    assert one(rules.momentum, make_frame, [{"price_change_1": 1.0, "momentum_acceleration": 1.0, "roc_10": 3.0}]) \
        > one(rules.momentum, make_frame, [{"price_change_1": 1.0}])        # acceleration/ROC now count


def test_trend_strength_is_signed_by_direction(make_frame):
    bull = one(rules.trend, make_frame, [{"adx_14": 40, "dmp_14": 35, "dmn_14": 10}])
    bear = one(rules.trend, make_frame, [{"adx_14": 40, "dmp_14": 10, "dmn_14": 35}])
    ranging = one(rules.trend, make_frame, [{"adx_14": 12, "dmp_14": 35, "dmn_14": 10}])
    assert bull > 0 > bear and bull == pytest.approx(-bear)
    assert ranging == 0                                    # no trend -> no opinion, whichever DI is higher


def test_price_action_patterns_are_symmetric(make_frame):
    prev_bear = {"open": 103, "high": 104, "low": 100, "close": 101}
    bull_engulf = {"open": 100.5, "high": 104, "low": 100, "close": 103.5}
    prev_bull = {"open": 101, "high": 104, "low": 100, "close": 103}
    bear_engulf = {"open": 103.5, "high": 104, "low": 100, "close": 100.5}
    up = one(rules.price_action, make_frame, [prev_bear, bull_engulf])
    down = one(rules.price_action, make_frame, [prev_bull, bear_engulf])
    assert up == pytest.approx(0.8) and down == pytest.approx(-0.8)
    assert np.isnan(rules.price_action(make_frame([prev_bear])).iloc[0])    # needs a previous candle


@pytest.mark.parametrize("name", sorted(rules.RULES))
def test_every_rule_is_bounded_on_random_data(name, make_frame):
    rng = np.random.default_rng(3)
    n = 500
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    rows = pd.DataFrame({
        "open": close + rng.normal(0, .3, n), "high": close + abs(rng.normal(0, .6, n)),
        "low": close - abs(rng.normal(0, .6, n)), "close": close,
        "rsi_14": rng.uniform(0, 100, n), "rsi_ema_10": rng.uniform(0, 100, n),
        "macd": rng.normal(0, 1, n), "macd_signal": rng.normal(0, 1, n), "macd_hist": rng.normal(0, 1, n),
        "bb_lower": close - 2, "bb_middle": close, "bb_upper": close + 2,
        "price_change_1": rng.normal(0, 2, n), "momentum_acceleration": rng.normal(0, 2, n),
        "roc_10": rng.normal(0, 4, n), "adx_14": rng.uniform(0, 70, n),
        "dmp_14": rng.uniform(0, 50, n), "dmn_14": rng.uniform(0, 50, n),
    }).to_dict("records")
    out = rules.RULES[name](make_frame(rows)).dropna()
    assert len(out) > 0
    assert out.between(-1.0, 1.0).all()