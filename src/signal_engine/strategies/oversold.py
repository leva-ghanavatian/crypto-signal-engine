import pandas as pd

from signal_engine.strategies.base import Strategy


class OversoldStrategy(Strategy):
    """
    Oversold opportunity strategy.

    Scaffold only: RSI-based eligibility will be added incrementally.
    """

    lookback_rows = 1

    def __init__(
        self,
        name: str = "oversold",
        version: str = "1",
    ) -> None:
        self.name = name
        self.version = version

    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        df = indicators.reset_index(drop=True).copy()

        out = pd.DataFrame({
            "ts": df.loc[:, "ts"],
            "signal": "BUY",
            "score": 1.0,
        })

        # No conditions implemented yet: emit no signals.
        return out.iloc[0:0].reset_index(drop=True)