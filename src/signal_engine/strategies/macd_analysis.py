import json

import numpy as np
import pandas as pd

from signal_engine.strategies.base import Strategy


class MacdAnalysisStrategy(Strategy):
    name = "macd_analysis"
    version = "1"
    lookback_rows = 21

    MIN_MOMENTUM = 0.50
    MAX_RSI = 65.0
    MIN_VOLUME_RATIO = 0.85

    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        output_columns = ["ts", "signal", "score", "details"]

        if indicators.empty:
            return pd.DataFrame(columns=output_columns)

        df = indicators.sort_values("ts").reset_index(drop=True).copy()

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

        # --------------------------------------------------
        # 1. Previous MACD values
        # --------------------------------------------------

        df["prev_macd"] = df["macd"].shift(1)
        df["prev_signal"] = df["macd_signal"].shift(1)
        df["prev_histogram"] = df["macd_hist"].shift(1)

        # --------------------------------------------------
        # 2. Actual volume SMA (20 previous candles)
        # Current candle is excluded, as in the SQL query.
        # --------------------------------------------------

        df["volume_sma_20"] = (
            df["volume"]
            .rolling(window=20, min_periods=20)
            .mean()
            .shift(1)
        )

        df["real_volume_ratio"] = np.where(
            df["volume_sma_20"] > 0,
            df["volume"] / df["volume_sma_20"],
            0.0,
        )

        # --------------------------------------------------
        # 3. MACD structural classification
        # --------------------------------------------------

        bullish_cross = (
            (df["prev_macd"] <= df["prev_signal"])
            & (df["macd"] > df["macd_signal"])
        )

        bearish_cross = (
            (df["prev_macd"] >= df["prev_signal"])
            & (df["macd"] < df["macd_signal"])
        )

        bullish_territory = (
            (df["macd"] > df["macd_signal"])
            & (df["macd_hist"] > 0)
        )

        bearish_territory = (
            (df["macd"] < df["macd_signal"])
            & (df["macd_hist"] < 0)
        )

        df["macd_signal_type"] = np.select(
            [
                bullish_cross,
                bearish_cross,
                bullish_territory,
                bearish_territory,
            ],
            [
                "BULLISH_CROSSOVER",
                "BEARISH_CROSSOVER",
                "BULLISH_TERRITORY",
                "BEARISH_TERRITORY",
            ],
            default="NEUTRAL",
        )

        # --------------------------------------------------
        # 4. Predicted direction
        # --------------------------------------------------

        df["predicted_direction"] = np.select(
            [
                bullish_cross,
                bearish_cross,
                df["macd"] > df["macd_signal"],
                df["macd"] < df["macd_signal"],
            ],
            ["UP", "DOWN", "UP", "DOWN"],
            default="SIDEWAYS",
        )

        # --------------------------------------------------
        # 5. Histogram trend
        # --------------------------------------------------

        df["histogram_trend"] = np.select(
            [
                df["macd_hist"] > df["prev_histogram"],
                df["macd_hist"] < df["prev_histogram"],
            ],
            ["STRENGTHENING", "WEAKENING"],
            default="STABLE",
        )

        # --------------------------------------------------
        # 6. Signal strength calculation (0-100)
        # --------------------------------------------------

        # Structural core
        structural_score = np.select(
            [
                bullish_cross,
                bullish_territory,
            ],
            [50, 25],
            default=10,
        )

        # Extra premium for bullish crossover below zero
        centerline_premium = (
            bullish_cross & (df["macd"] < 0)
        ).astype(int) * 20

        # Momentum contribution
        momentum_score = np.select(
            [
                df["price_change_1"] > 1.5,
                df["price_change_1"] > 0.5,
            ],
            [20, 10],
            default=0,
        )

        # Volume contribution
        volume_score = (
            (df["volume_sma_20"] > 0)
            & (df["real_volume_ratio"] >= 1.5)
        ).astype(int) * 10

        df["signal_strength"] = (
            structural_score
            + centerline_premium
            + momentum_score
            + volume_score
        )

        # --------------------------------------------------
        # 7. Confirmation level
        # --------------------------------------------------

        df["confirmation_level"] = np.select(
            [
                (df["price_change_1"] > 1.5)
                & (df["macd_hist"] > 0),

                (df["price_change_1"] > 0.5)
                & (df["macd_hist"] > 0),

                (df["price_change_1"] < -0.5)
                & (df["macd_hist"] > 0),

                (df["price_change_1"] > 0.5)
                & (df["macd_hist"] < 0),
            ],
            [
                "STRONG_CONFIRMATION",
                "WEAK_CONFIRMATION",
                "BULLISH_DIVERGENCE_WARNING",
                "BEARISH_DIVERGENCE_WARNING",
            ],
            default="NEEDS_CONFIRMATION",
        )

        # --------------------------------------------------
        # 8. SQL eligibility filters
        # --------------------------------------------------

        eligible = (
            (df["price_change_1"] >= self.MIN_MOMENTUM)
            & (df["rsi_14"] <= self.MAX_RSI)
            & (df["real_volume_ratio"] >= self.MIN_VOLUME_RATIO)
        )

        result = df.loc[eligible].copy()

        if result.empty:
            return pd.DataFrame(columns=output_columns)

        # --------------------------------------------------
        # 9. Build strategy output
        # --------------------------------------------------

        result["score"] = (
            result["signal_strength"] / 100.0
        ).clip(0.0, 1.0)

        result["details"] = result.apply(
            lambda row: json.dumps(
                {
                    "macd_signal": row["macd_signal_type"],
                    "predicted_direction": row["predicted_direction"],
                    "confirmation_level": row["confirmation_level"],
                    "histogram_trend": row["histogram_trend"],
                    "momentum_1h_pct": row["price_change_1"],
                    "rsi": row["rsi_14"],
                    "volume_ratio": row["real_volume_ratio"],
                    "macd_line": row["macd"],
                    "signal_line": row["macd_signal"],
                    "histogram": row["macd_hist"],
                    "signal_strength": int(row["signal_strength"]),
                },
                default=str,
            ),
            axis=1,
        )

        result = result.rename(
            columns={"macd_signal_type": "signal"}
        )

        return result[output_columns].reset_index(drop=True)
