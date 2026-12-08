import numpy as np
import pandas as pd

from signal_engine.strategies.base import Strategy


class MomentumStrategy(Strategy):
    """
    Detects building momentum and volume surges.

    Implements the logic from 03_momentum_detection.sql.

    The strategy is bullish-only, just like the original SQL query:
    it looks for positive momentum confirmed by volume, while avoiding
    overbought RSI conditions.
    """

    name = "momentum"
    version = "1"
    lookback_rows = 20

    # SQL strategy parameters
    MIN_MOMENTUM_PCT = 0.50
    MAX_RSI_ENTRY = 63.00
    MIN_VOLUME_RATIO = 1.20

    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        df = indicators.sort_values("ts").reset_index(drop=True).copy()

        # ---------------------------------------------------------
        # 1. Calculate the volume SMA using the PREVIOUS 20 candles.
        # The current candle must not be included in its own average.
        # ---------------------------------------------------------
        volume_sma_20 = (
            df["volume"]
            .rolling(window=20, min_periods=20)
            .mean()
            .shift(1)
        )

        df["real_volume_ratio"] = (
            df["volume"] / volume_sma_20.replace(0, np.nan)
        )

        # ---------------------------------------------------------
        # 2. Calculate relative ATR.
        # The existing project stores absolute ATR (atr_14),
        # while the SQL query uses normalized ATRr_14.
        # We normalize it by closing price.
        # ---------------------------------------------------------
        df["relative_atr_14"] = (
            df["atr_14"] / df["close"].replace(0, np.nan)
        )

        # No signals emitted yet: strategy logic will be added incrementally.
        return pd.DataFrame(
            columns=["ts", "signal", "score", "details"]
        )