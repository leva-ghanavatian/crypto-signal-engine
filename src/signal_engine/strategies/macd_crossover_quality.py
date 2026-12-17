import json

import pandas as pd

from .base import Strategy


class MACDCrossoverQualityStrategy(Strategy):
    name = "macd_crossover_quality"
    version = "1.0.0"
    lookback_rows = 21

    MIN_VOLUME_RATIO = 1.20
    MAX_RSI_ENTRY = 62.00
    REQUIRE_SUB_ZERO_CROSS = False

    OUTPUT_COLUMNS = ["ts", "signal", "score", "details"]

    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        if indicators.empty:
            return pd.DataFrame(columns=self.OUTPUT_COLUMNS)

        df = indicators.copy()

        # Canonical database names first, legacy names as fallbacks.
        aliases = {
            "ts": ["ts", "timestamp"],
            "close": ["close"],
            "rsi": ["rsi_14", "rsi", "RSI"],
            "volume": ["volume"],
            "momentum_1h": ["price_change_1"],
            "momentum_2h": ["price_change_2"],
            "macd": [
                "macd",
                "MACD_12_26_9",
                "macd_line",
            ],
            "signal_line": [
                "macd_signal",
                "MACDs_12_26_9",
                "signal_line",
            ],
            "histogram": [
                "macd_hist",
                "MACDh_12_26_9",
                "macd_histogram",
            ],
        }

        columns = {}

        for field, candidates in aliases.items():
            column = next(
                (name for name in candidates if name in df.columns),
                None,
            )

            if column is None:
                raise ValueError(
                    f"MACDCrossoverQualityStrategy requires '{field}'. "
                    f"Accepted names: {candidates}"
                )

            columns[field] = column

        df = df.sort_values(columns["ts"]).reset_index(drop=True)

        numeric_fields = [
            "close",
            "rsi",
            "volume",
            "momentum_1h",
            "momentum_2h",
            "macd",
            "signal_line",
            "histogram",
        ]

        for field in numeric_fields:
            df[field] = pd.to_numeric(
                df[columns[field]],
                errors="coerce",
            )

        df["ts"] = pd.to_numeric(
            df[columns["ts"]],
            errors="coerce",
        )

        # ---------------------------------------------------------
        # 1. Previous MACD values
        # ---------------------------------------------------------

        df["prev_macd"] = df["macd"].shift(1)
        df["prev_signal"] = df["signal_line"].shift(1)
        df["prev_histogram"] = df["histogram"].shift(1)

        # ---------------------------------------------------------
        # 2. Volume SMA20 and histogram standard deviation
        # ---------------------------------------------------------

        # SQL window: 20 preceding rows, excluding current row.
        df["volume_sma_20"] = (
            df["volume"].rolling(window=20, min_periods=20).mean().shift(1)
        )

        df["hist_std_dev_20"] = (
            df["histogram"].rolling(window=20, min_periods=20).std(ddof=1).shift(1)
        )

        # ---------------------------------------------------------
        # 3. Normalized separation velocity
        # ---------------------------------------------------------

        df["normalized_separation_velocity"] = (
            (df["histogram"] - df["prev_histogram"])
            / df["hist_std_dev_20"].where(df["hist_std_dev_20"] > 0)
        ).fillna(0.0)

        df["raw_line_separation"] = (df["macd"] - df["signal_line"]).abs()

        df["volume_ratio"] = (df["volume"] / df["volume_sma_20"]).where(
            df["volume_sma_20"] > 0, 0.0
        )

        # ---------------------------------------------------------
        # 4. Detect exact crossover events
        # ---------------------------------------------------------

        bullish = (df["prev_macd"] <= df["prev_signal"]) & (
            df["macd"] > df["signal_line"]
        )

        bearish = (df["prev_macd"] >= df["prev_signal"]) & (
            df["macd"] < df["signal_line"]
        )

        df["crossover_type"] = "NO_CROSSOVER"
        df.loc[bullish, "crossover_type"] = "BULLISH_CROSSOVER"
        df.loc[bearish, "crossover_type"] = "BEARISH_CROSSOVER"

        # ---------------------------------------------------------
        # 5. Score angular separation velocity
        # ---------------------------------------------------------

        velocity = df["normalized_separation_velocity"]

        velocity_score = pd.Series(0, index=df.index)

        velocity_score.loc[velocity > 0.00] = 10
        velocity_score.loc[velocity >= 0.75] = 25
        velocity_score.loc[velocity >= 1.50] = 40

        # ---------------------------------------------------------
        # 6. Score MACD territory
        # ---------------------------------------------------------

        territory_score = pd.Series(0, index=df.index)

        territory_score.loc[bullish & (df["macd"] >= 0.00)] = 15

        territory_score.loc[bullish & (df["macd"] < 0.00)] = 30

        # ---------------------------------------------------------
        # 7. Score volume confirmation
        # ---------------------------------------------------------

        volume_score = pd.Series(0, index=df.index)

        volume_score.loc[df["volume_ratio"] >= 1.15] = 10
        volume_score.loc[df["volume_ratio"] >= 1.50] = 20

        # ---------------------------------------------------------
        # 8. Score price momentum
        # ---------------------------------------------------------

        momentum_score = (df["momentum_1h"] > 0.40).astype(int) * 10

        # ---------------------------------------------------------
        # 9. Final crossover quality score
        # ---------------------------------------------------------

        df["quality_score"] = (
            velocity_score + territory_score + volume_score + momentum_score
        ).astype(int)

        # ---------------------------------------------------------
        # 10. Classification
        # ---------------------------------------------------------

        df["signal"] = "LOW_CONFIDENCE_DRIFT_CROSS"

        df.loc[
            (df["crossover_type"] == "BULLISH_CROSSOVER") & (df["quality_score"] >= 50),
            "signal",
        ] = "STANDARD_TREND_CONTINUATION_BUY"

        df.loc[
            (df["crossover_type"] == "BULLISH_CROSSOVER") & (df["quality_score"] >= 75),
            "signal",
        ] = "STRONG_VALIDATED_REVERSAL_BUY"

        df.loc[
            (df["crossover_type"] == "BEARISH_CROSSOVER") & (df["quality_score"] >= 65),
            "signal",
        ] = "HIGH_VELOCITY_TREND_REJECTION_EXIT"

        # ---------------------------------------------------------
        # 11. Operational filters
        # ---------------------------------------------------------

        # Every candle is judged on its own data and freshness is the
        # notifier's max_age_candles.
        has_crossover = df["crossover_type"] != "NO_CROSSOVER"

        if self.REQUIRE_SUB_ZERO_CROSS:
            sub_zero = df["macd"] < 0.00
        else:
            sub_zero = pd.Series(True, index=df.index)

        entry_filter = (df["crossover_type"] == "BEARISH_CROSSOVER") | (
            (df["volume_ratio"] >= self.MIN_VOLUME_RATIO)
            & (df["rsi"] <= self.MAX_RSI_ENTRY)
        )

        eligible = (
            has_crossover
            & sub_zero
            & entry_filter
            & (df["signal"] != "LOW_CONFIDENCE_DRIFT_CROSS")
        )

        result = df.loc[eligible].copy()

        if result.empty:
            return pd.DataFrame(columns=self.OUTPUT_COLUMNS)

        # ---------------------------------------------------------
        # 12. Build standard strategy output
        # ---------------------------------------------------------

        output = []

        for _, row in result.iterrows():
            details = {
                "strategy": self.name,
                "crossover_type": row["crossover_type"],
                "crossover_quality_score": int(row["quality_score"]),
                "angular_cross_velocity": round(
                    float(row["normalized_separation_velocity"]), 2
                ),
                "real_volume_ratio": round(float(row["volume_ratio"]), 2),
                "momentum_1h_pct": round(float(row["momentum_1h"]), 2),
                "momentum_2h_pct": round(float(row["momentum_2h"]), 2),
                "macd_line": round(float(row["macd"]), 4),
                "signal_line": round(float(row["signal_line"]), 4),
                "histogram": round(float(row["histogram"]), 4),
                "raw_line_separation": round(float(row["raw_line_separation"]), 4),
                "rsi": round(float(row["rsi"]), 1),
            }

            output.append(
                {
                    "ts": row["ts"],
                    "signal": row["signal"],
                    "score": float(row["quality_score"]) / 100.0,
                    "details": json.dumps(details),
                }
            )

        return pd.DataFrame(
            output,
            columns=self.OUTPUT_COLUMNS,
        )
