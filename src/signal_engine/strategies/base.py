from abc import ABC, abstractmethod

import pandas as pd


class Strategy(ABC):
    """A strategy turns indicator rows into signals. It must be pure: no I/O, no globals."""

    name: str
    version: str
    lookback_rows: int = 0      # previous rows needed before the first row being scored

    @abstractmethod
    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        """indicators: ts + raw + indicator columns, ascending ts, ONE symbol/timeframe.

        Returns columns: ts, signal, score (-1..+1), details (JSON text) - only for rows
        that could be scored. Row t may use rows <= t only.
        """