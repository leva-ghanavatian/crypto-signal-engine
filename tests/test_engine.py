import numpy as np
import pandas as pd
import pytest

from signal_engine.domain.indicator_columns import INDICATOR_COLUMNS
from signal_engine.indicators.engine import compute_indicators


def candles(n, start_ts=1_700_000_000, seed=1, step=3600):
    rng = np.random.default_rng(seed)
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    return pd.DataFrame({"ts": start_ts + np.arange(n) * step, "open": close - .2, "high": close + 1,
                         "low": close - 1, "close": close, "volume": rng.uniform(1, 9, n)})


@pytest.mark.parametrize("n", [1, 5, 30, 60, 120])
def test_short_histories_do_not_crash(n):
    out = compute_indicators(candles(n))
    assert list(out.columns) == INDICATOR_COLUMNS and len(out) == n


def test_no_lookahead():
    df = candles(300)
    full, cut = compute_indicators(df), compute_indicators(df.iloc[:200])
    for col in INDICATOR_COLUMNS:
        assert np.allclose(full[col].iloc[:200], cut[col], equal_nan=True, rtol=1e-9), col


def test_vwap_resets_at_local_midnight_not_utc():
    # Nobitex candles open at :30 UTC. Tehran midnight (UTC+3:30) is 20:30 UTC = the 4th candle below.
    start = int(pd.Timestamp("2026-11-26 17:30", tz="UTC").timestamp())
    df = candles(100, start_ts=start)
    tehran = compute_indicators(df, tz="Asia/Tehran")["vwap"]
    utc = compute_indicators(df, tz="UTC")["vwap"]
    typical = (df["high"] + df["low"] + df["close"]) / 3
    assert tehran.iloc[3] == pytest.approx(typical.iloc[3])        # fresh day: VWAP == that candle's typical price
    assert utc.iloc[3] != pytest.approx(typical.iloc[3])           # UTC day has not reset yet
    assert tehran.iloc[2] != pytest.approx(typical.iloc[2])        # still accumulating before local midnight