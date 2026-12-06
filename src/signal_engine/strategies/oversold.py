import pandas as pd

from signal_engine.strategies.base import Strategy


class OversoldStrategy(Strategy):
    """
    Oversold opportunity strategy.

    Uses RSI as an eligibility filter, then checks momentum
    and MACD histogram improvement.
    """

    lookback_rows = 1

    def __init__(
        self,
        name: str = "oversold",
        version: str = "1",
        rsi_min: float = 20.0,
        rsi_max: float = 42.0,
    ) -> None:
        self.name = name
        self.version = version

        self.rsi_min = rsi_min
        self.rsi_max = rsi_max

    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        df = indicators.reset_index(drop=True).copy()

        required = [
            "ts",
            "rsi_14",
            "macd_hist",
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

        selected = rsi_ok & macd_improving & momentum_ok

        out = pd.DataFrame({
            "ts": df.loc[selected, "ts"],
            "signal": "BUY",
            "score": 1.0,
        })

        return out.reset_index(drop=True)