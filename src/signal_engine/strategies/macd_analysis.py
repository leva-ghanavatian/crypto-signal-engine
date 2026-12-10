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
        return pd.DataFrame(columns=["ts", "signal", "score", "details"])