import pandas as pd

from signal_engine.strategies.base import Strategy


class MacdAnalysisStrategy(Strategy):
    name = "macd_analysis"
    version = "1"
    lookback_rows = 1

    MIN_MOMENTUM = 0.50
    MAX_RSI = 65.0
    MIN_VOLUME_RATIO = 0.85

    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        df = indicators.reset_index(drop=True).copy()

        output_columns = ["ts", "signal", "score", "details"]

        if df.empty:
            return pd.DataFrame(columns=output_columns)

        required = [
            "ts",
            "close",
            "price_change_1",
            "rsi_14",
            "volume",
            "macd",
            "macd_signal",
            "macd_hist",
        ]

        missing = [col for col in required if col not in df.columns]
        if missing:
            raise ValueError(
                f"Missing columns for MACD analysis: {missing}"
            )

        return pd.DataFrame(columns=output_columns)