import json

import pandas as pd

from signal_engine.strategies.base import Strategy


class OversoldStrategy(Strategy):
    """
    Oversold opportunity strategy.

    Uses RSI as an eligibility filter, then checks momentum,
    MACD histogram improvement, volume confirmation and trend.
    """

    # One previous row is required to evaluate the MACD histogram
    # improvement condition.
    lookback_rows = 1

    def __init__(
        self,
        name: str = "oversold",
        version: str = "1",
        rsi_min: float = 20.0,
        rsi_max: float = 42.0,
        volume_period: int = 20,
        min_volume_ratio: float = 1.0,
        min_adx: float = 15.0,
        require_above_ema50: bool = True,
    ) -> None:
        self.name = name
        self.version = version

        self.rsi_min = rsi_min
        self.rsi_max = rsi_max
        self.volume_period = volume_period
        self.min_volume_ratio = min_volume_ratio
        self.min_adx = min_adx
        self.require_above_ema50 = require_above_ema50

    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        """
        Evaluate indicator frame and return BUY signals.

        Required indicator columns:
        ts, close, volume, rsi_14, macd_hist, adx_14,
        ema_50, price_change_1.

        Emits one row per qualifying bar with columns:
        ts, signal, score, details.
        """
        df = indicators.reset_index(drop=True).copy()

        required = [
            "ts",
            "close",
            "volume",
            "rsi_14",
            "macd_hist",
            "adx_14",
            "ema_50",
            "price_change_1",
        ]

        missing = [column for column in required if column not in df.columns]
        if missing:
            raise ValueError(
                f"{self.name}: missing indicator columns: {missing}"
            )

        # RSI eligibility range.
        rsi_ok = df["rsi_14"].between(
            self.rsi_min,
            self.rsi_max,
            inclusive="both",
        )

        # Cache previous histogram to reuse in both the filter
        # and the per-signal details payload.
        previous_macd_hist = df["macd_hist"].shift(1)

        # MACD histogram must be improving.
        macd_improving = df["macd_hist"] > previous_macd_hist

        # Price momentum must be positive.
        momentum_ok = df["price_change_1"] > 0

        # Current volume compared with its rolling average.
        average_volume = df["volume"].rolling(
            window=self.volume_period,
            min_periods=self.volume_period,
        ).mean()

        volume_ratio = df["volume"] / average_volume
        volume_ok = volume_ratio >= self.min_volume_ratio

        # ADX trend-strength filter.
        adx_ok = df["adx_14"] >= self.min_adx

        # Optional EMA50 protection.
        if self.require_above_ema50:
            ema_ok = df["close"] >= df["ema_50"]
        else:
            ema_ok = pd.Series(True, index=df.index)

        # Every condition must be satisfied.
        eligible = (
            rsi_ok
            & macd_improving
            & momentum_ok
            & volume_ok
            & adx_ok
            & ema_ok
        )

        valid = (
            df[required].notna().all(axis=1)
            & average_volume.notna()
            & previous_macd_hist.notna()
        )

        selected = eligible & valid

        out = pd.DataFrame({
            "ts": df.loc[selected, "ts"],
            "signal": "BUY",
            "score": 1.0,
        })

        details = []
        for index in df.index[selected]:
            details.append({
                "rsi": round(float(df.at[index, "rsi_14"]), 3),
                "macd_hist": round(float(df.at[index, "macd_hist"]), 8),
                "previous_macd_hist": round(
                    float(previous_macd_hist.at[index]), 8
                ),
                "price_change_1": round(
                    float(df.at[index, "price_change_1"]), 3
                ),
                "volume_ratio": round(float(volume_ratio.at[index]), 3),
                "adx": round(float(df.at[index, "adx_14"]), 3),
                "close": float(df.at[index, "close"]),
                "ema_50": float(df.at[index, "ema_50"]),
            })

        out["details"] = [json.dumps(item) for item in details]

        return out.reset_index(drop=True)