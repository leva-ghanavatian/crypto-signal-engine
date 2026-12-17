"""Contract test: a strategy's output for candle t may depend only on candles t-lookback_rows .. t.

SignalService evaluates, every hour, a window that starts `lookback_rows` candles before the last stored
signal. If a strategy needs more history than it declares (or looks at the end of its window), the live
hourly result differs from a full-history run, silently. This test replays exactly that.
"""
import numpy as np
import pandas as pd
import pytest

from signal_engine.domain.indicator_columns import INDICATOR_COLUMNS, RAW_COLUMNS
from signal_engine.indicators.engine import compute_indicators
from signal_engine.strategies.bb_squeeze_duration import BollingerSqueezeDurationStrategy
from signal_engine.strategies.bollinger import BollingerStrategy
from signal_engine.strategies.divergence_detection import DivergenceDetectionStrategy
from signal_engine.strategies.high_gain_scanner import HighGainScannerStrategy
from signal_engine.strategies.macd_analysis import MacdAnalysisStrategy
from signal_engine.strategies.macd_crossover_quality import MACDCrossoverQualityStrategy
from signal_engine.strategies.master_signal_aggregator import MasterSignalAggregatorStrategy
from signal_engine.strategies.momentum import MomentumStrategy
from signal_engine.strategies.oversold import OversoldStrategy

N, START, END = 900, 500, 800          # replay the hours START..END-1


@pytest.fixture(scope="module")
def market() -> pd.DataFrame:
    rng = np.random.default_rng(3)
    ret = rng.normal(0, .012, N) + np.where(np.arange(N) % 70 < 12, .006, 0)      # trends + noise
    close = 100 * np.exp(np.cumsum(ret))
    op = np.r_[close[0], close[:-1]]
    candles = pd.DataFrame({
        "ts": 1_700_000_000 + np.arange(N) * 3600, "open": op, "close": close,
        "high": np.maximum(op, close) * (1 + abs(rng.normal(0, .004, N))),
        "low": np.minimum(op, close) * (1 - abs(rng.normal(0, .004, N))),
        "volume": rng.lognormal(3, .6, N) * (1 + 3 * (rng.random(N) < .1))})
    ind = compute_indicators(candles)
    ind.insert(0, "ts", candles["ts"].values)
    for col in RAW_COLUMNS:
        ind[col] = candles[col].values
    return ind.astype({"ts": "int64"})


@pytest.fixture(scope="module")
def pullbacks() -> pd.DataFrame:
    """Hand-built frame in which every candle satisfies the oversold strategy (it is rarely met by chance)."""
    df = pd.DataFrame({c: np.nan for c in ["ts", *RAW_COLUMNS, *INDICATOR_COLUMNS]}, index=range(N))
    df["ts"] = 1_700_000_000 + np.arange(N) * 3600
    df["close"], df["ema_50"], df["volume"] = 100.0, 95.0, np.where(np.arange(N) % 7 == 0, 30.0, 10.0)
    df["rsi_14"], df["adx_14"], df["price_change_1"] = 30.0, 25.0, 0.5
    df["macd_hist"] = np.sin(np.arange(N) / 3.0)
    return df.astype({"ts": "int64"})


def live_replay(strategy, ind: pd.DataFrame) -> dict[int, tuple]:
    """What the hourly service stores: each hour sees only `lookback_rows` candles before the previous one."""
    stored = {}
    for k in range(START, END):
        window = ind.iloc[k - 1 - strategy.lookback_rows: k + 1].reset_index(drop=True)
        out = strategy.evaluate(window)
        out = out[out["ts"] == int(window["ts"].iloc[-1])]
        stored.update({int(r.ts): (r.signal, round(float(r.score), 6)) for r in out.itertuples()})
    return stored


def full_history(strategy, ind: pd.DataFrame) -> dict[int, tuple]:
    out = strategy.evaluate(ind.iloc[:END].reset_index(drop=True))
    lo, hi = int(ind["ts"].iloc[START]), int(ind["ts"].iloc[END - 1])
    return {int(r.ts): (r.signal, round(float(r.score), 6)) for r in out.itertuples() if lo <= r.ts <= hi}


# Strategies that screen "the last N hours of the window" (copied from the SQL) are NOT causal yet.
# strict xfail: when one is fixed this test fails until the marker is removed, so the list cannot go stale.
NOT_CAUSAL_YET = "scores only the trailing hours of whatever window it is given"
CASES = [
    pytest.param(MomentumStrategy, "market", id="momentum"),
    pytest.param(BollingerStrategy, "market", id="bollinger"),
    pytest.param(MacdAnalysisStrategy, "market", id="macd_analysis"),
    pytest.param(OversoldStrategy, "pullbacks", id="oversold"),
    pytest.param(HighGainScannerStrategy, "market", id="high_gain_scanner"),
    pytest.param(MACDCrossoverQualityStrategy, "market", id="macd_crossover_quality"),
    pytest.param(BollingerSqueezeDurationStrategy, "market", id="bb_squeeze_duration"),
    pytest.param(lambda: DivergenceDetectionStrategy(direction="ALL"), "market", id="divergence_detection"),
    pytest.param(MasterSignalAggregatorStrategy, "market", id="master_signal_aggregator"),
]


@pytest.mark.parametrize("make, data", CASES)
def test_hourly_replay_equals_full_history(make, data, request):
    strategy, ind = make(), request.getfixturevalue(data)
    full = full_history(strategy, ind)
    assert len(full) >= 3, "the fixture must make this strategy emit signals, otherwise the test proves nothing"
    assert live_replay(strategy, ind) == full