import json
from dataclasses import dataclass

import numpy as np
import pandas as pd

from signal_engine.strategies.base import Strategy
from signal_engine.strategies.rules import RULES


@dataclass(frozen=True)
class Thresholds:
    strong_buy: float = 0.5
    buy: float = 0.2
    sell: float = -0.2
    strong_sell: float = -0.5


class CompositeStrategy(Strategy):
    """Weighted average of signed rules. Symmetric: bearish evidence lowers the score."""

    lookback_rows = 1           # crossover and candlestick rules look one row back

    def __init__(self, name: str, version: str, weights: dict[str, float],
                 thresholds: Thresholds | None = None, min_weight_coverage: float = 0.8) -> None:
        unknown = set(weights) - set(RULES)
        if unknown:
            raise ValueError(f"unknown rules in weights: {sorted(unknown)}")
        if not weights or any(w <= 0 for w in weights.values()):
            raise ValueError("weights must be non-empty and positive")
        self.name, self.version = name, version
        self.weights = dict(weights)
        self.thresholds = thresholds or Thresholds()
        self.min_weight_coverage = min_weight_coverage

    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        output_columns = ["ts", "signal", "score", "details"]
        if indicators.empty:
            return pd.DataFrame(columns=output_columns)

        df = indicators.sort_values("ts").reset_index(drop=True)
        scores = pd.DataFrame({name: RULES[name](df) for name in self.weights})
        w = pd.Series(self.weights)
        present = scores.notna().mul(w, axis=1).sum(axis=1)          # weight that could be evaluated
        total = scores.fillna(0.0).mul(w, axis=1).sum(axis=1)
        score = (total / present.replace(0.0, np.nan)).clip(-1.0, 1.0)
        valid = (present / w.sum() >= self.min_weight_coverage) & score.notna()

        t = self.thresholds
        label = np.select(
            [score >= t.strong_buy, score >= t.buy, score <= t.strong_sell, score <= t.sell],
            ["STRONG_BUY", "BUY", "STRONG_SELL", "SELL"], default="NEUTRAL")

        out = pd.DataFrame({"ts": df["ts"], "signal": label, "score": score})[valid & (label != "NEUTRAL")]
        if out.empty:
            return pd.DataFrame(columns=output_columns)

        out["details"] = scores.loc[out.index].round(3).apply(
            lambda r: json.dumps({k: v for k, v in r.items() if pd.notna(v)}), axis=1)
        return out[output_columns].reset_index(drop=True)