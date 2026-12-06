import pandas as pd

from signal_engine.strategies.base import Strategy


class OversoldStrategy(Strategy):
    """
    Oversold opportunity strategy.

    Uses RSI as an eligibility filter, then checks momentum,
    MACD histogram improvement, volume confirmation and trend.
    """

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
    ) -> None:
        self.name = name
        self.version = version

        self.rsi_min = rsi_min
        self.rsi_max = rsi_max
        self.volume_period = volume_period
        self.min_volume_ratio = min_volume_ratio
        self.min_adx = min_adx

    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        df = indicators.reset_index(drop=True).copy()

        required = [
            "ts",
            "volume",
            "rsi_14",
            "macd_hist",
            "adx_14",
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

        # MACD histogram must be improving.
        macd_improving = df["macd_hist"] > df["macd_hist"].shift(1)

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

        selected = (
            rsi_ok
            & macd_improving
            & momentum_ok
            & volume_ok
            & adx_ok
        )

        out = pd.DataFrame({
            "ts": df.loc[selected, "ts"],
            "signal": "BUY",
            "score": 1.0,
        })

        return out.reset_index(drop=True)