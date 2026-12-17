import json

import numpy as np
import pandas as pd

from signal_engine.strategies.base import Strategy


class BollingerStrategy(Strategy):
    name = "bollinger"
    version = "1"
    lookback_rows = 21

    MAX_BANDWIDTH_SQUEEZE = 8.50
    MIN_BANDWIDTH_EXPANSION = 0.75
    MIN_MOMENTUM = 0.50
    MIN_VOLUME_RATIO = 1.20

    REQUIRE_RISING_MIDDLE = False
    MIN_MIDDLE_RISE_PCT = 0.15
    EXCLUDE_OVERBOUGHT = True
    SIGNAL_MODE = "ALL"

    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        output_columns = ["ts", "signal", "score", "details"]

        if indicators.empty:
            return pd.DataFrame(columns=output_columns)

        df = indicators.sort_values("ts").reset_index(drop=True).copy()

        # Resolve indicator names without depending on capitalization.
        columns = {str(col).lower(): col for col in df.columns}

        def get_column(*names):
            for name in names:
                if name.lower() in columns:
                    return df[columns[name.lower()]]
            raise ValueError(
                f"Missing required indicator column. Expected one of: {names}"
            )

        close = get_column("close")
        momentum = get_column("price_change_1")
        rsi = get_column("rsi_14", "rsi", "RSI")
        volume = get_column("volume")

        bb_middle = get_column(
            "bbm_20_2.0_2.0",
            "BBM_20_2.0_2.0",
            "bb_middle",
        )

        bb_upper = get_column(
            "bbu_20_2.0_2.0",
            "BBU_20_2.0_2.0",
            "bb_upper",
        )

        bb_lower = get_column(
            "bbl_20_2.0_2.0",
            "BBL_20_2.0_2.0",
            "bb_lower",
        )

        # --------------------------------------------------
        # 1. Calculate bandwidth
        # --------------------------------------------------

        df["bandwidth_pct"] = np.where(
            bb_middle > 0,
            (bb_upper - bb_lower) / bb_middle * 100,
            100.0,
        )

        # --------------------------------------------------
        # 2. Previous candle values
        # --------------------------------------------------

        df["prev_middle"] = bb_middle.shift(1)
        df["prev_middle_2"] = bb_middle.shift(2)
        df["prev_bandwidth"] = df["bandwidth_pct"].shift(1)

        # --------------------------------------------------
        # 3. True volume SMA20
        # Current candle is excluded.
        # --------------------------------------------------

        df["volume_sma_20"] = (
            volume.rolling(window=20, min_periods=1)
            .mean()
            .shift(1)
        )

        df["real_volume_ratio"] = np.where(
            df["volume_sma_20"] > 0,
            volume / df["volume_sma_20"],
            0.0,
        )

        # --------------------------------------------------
        # 4. Tactical metrics
        # --------------------------------------------------

        df["momentum_1h_pct"] = momentum
        df["rsi_value"] = rsi

        df["bandwidth_expansion_velocity"] = (
            df["bandwidth_pct"] - df["prev_bandwidth"]
        )

        band_width = bb_upper - bb_lower

        df["bb_position_pct"] = np.where(
            band_width > 0,
            (close - bb_lower) / band_width * 100,
            50.0,
        )

        df["middle_band_slope_pct"] = np.where(
            df["prev_middle"] > 0,
            (bb_middle - df["prev_middle"])
            / df["prev_middle"] * 100,
            0.0,
        )

        # --------------------------------------------------
        # 5. Squeeze classification
        # --------------------------------------------------

        df["squeeze_classification"] = np.select(
            [
                df["bandwidth_pct"] < 5.0,
                df["bandwidth_pct"].between(5.0, 8.5),
                df["bandwidth_pct"].between(8.5, 12.0),
            ],
            [
                "EXTREME_SQUEEZE",
                "TIGHT_SQUEEZE",
                "NORMAL_RANGE",
            ],
            default="WIDE_EXPANDED",
        )

        # --------------------------------------------------
        # 6. Burst direction
        # --------------------------------------------------

        bullish_burst_active = (
            (close >= bb_upper)
            & (
                df["bandwidth_pct"]
                > df["prev_bandwidth"] + self.MIN_BANDWIDTH_EXPANSION
            )
        )

        bullish_burst_starting = (
            (close >= bb_upper)
            & (
                df["bandwidth_pct"]
                <= self.MAX_BANDWIDTH_SQUEEZE
            )
        )

        uptrend_starting = (
            (close > bb_middle)
            & (
                df["prev_bandwidth"]
                <= self.MAX_BANDWIDTH_SQUEEZE
            )
            & (
                df["bandwidth_pct"] > df["prev_bandwidth"]
            )
        )

        bearish_burst_active = (
            (close <= bb_lower)
            & (
                df["bandwidth_pct"]
                > df["prev_bandwidth"] + self.MIN_BANDWIDTH_EXPANSION
            )
        )

        df["burst_direction"] = np.select(
            [
                bullish_burst_active,
                bullish_burst_starting,
                uptrend_starting,
                bearish_burst_active,
            ],
            [
                "BULLISH_BURST_ACTIVE",
                "BULLISH_BURST_STARTING",
                "UPTREND_STARTING",
                "BEARISH_BURST_ACTIVE",
            ],
            default="STABLE_OR_RANGING",
        )

        # --------------------------------------------------
        # 7. Confidence score (0-100)
        # --------------------------------------------------

        expansion_score = np.select(
            [
                df["bandwidth_expansion_velocity"] >= 1.5,
                df["bandwidth_expansion_velocity"] >= 0.5,
                df["bandwidth_pct"] <= 6.0,
            ],
            [30, 20, 15],
            default=5,
        )

        volume_score = np.select(
            [
                df["real_volume_ratio"] >= 1.8,
                df["real_volume_ratio"] >= 1.2,
            ],
            [30, 15],
            default=0,
        )

        position_score = np.select(
            [
                df["bb_position_pct"] >= 95,
                df["bb_position_pct"] >= 80,
            ],
            [20, 10],
            default=0,
        )

        slope_score = np.select(
            [
                df["middle_band_slope_pct"] >= 0.25,
                df["middle_band_slope_pct"] > 0.0,
            ],
            [20, 10],
            default=0,
        )

        df["burst_confidence_score"] = (
            expansion_score
            + volume_score
            + position_score
            + slope_score
        )

        # --------------------------------------------------
        # 8. Tactical execution signal
        # --------------------------------------------------

        trend_misalignment = (
            self.REQUIRE_RISING_MIDDLE
            & (
                df["middle_band_slope_pct"]
                < self.MIN_MIDDLE_RISE_PCT
            )
        )

        bullish_direction = df["burst_direction"].isin(
            [
                "BULLISH_BURST_ACTIVE",
                "BULLISH_BURST_STARTING",
                "UPTREND_STARTING",
            ]
        )

        df["tactical_execution_signal"] = np.select(
            [
                trend_misalignment,
                bullish_direction
                & (df["burst_confidence_score"] >= 65),
                df["burst_direction"].isin(
                    [
                        "BULLISH_BURST_ACTIVE",
                        "BULLISH_BURST_STARTING",
                    ]
                ),
            ],
            [
                "FILTERED_OUT (TREND_MISALIGNMENT)",
                "TRIGGER_BUY_EXECUTION",
                "TACTICAL_WATCH_LIST",
            ],
            default="NO_SIGNAL",
        )

        # --------------------------------------------------
        # 9. Operational filters from SQL
        # --------------------------------------------------

        eligible = (
            (df["momentum_1h_pct"] >= self.MIN_MOMENTUM)
            & (
                df["real_volume_ratio"]
                >= self.MIN_VOLUME_RATIO
            )
        )

        if self.EXCLUDE_OVERBOUGHT:
            eligible &= df["rsi_value"] <= 68.0

        if self.SIGNAL_MODE == "BUY_ONLY":
            eligible &= (
                bullish_direction
                & (df["burst_confidence_score"] >= 50)
            )

        elif self.SIGNAL_MODE == "WATCH_ONLY":
            eligible &= (
                df["bandwidth_pct"]
                <= self.MAX_BANDWIDTH_SQUEEZE
            )

        result = df.loc[eligible].copy()

        if result.empty:
            return pd.DataFrame(columns=output_columns)

        result["signal"] = result["tactical_execution_signal"]
        result = result[
            ~result["signal"].isin(["NO_SIGNAL"])
            & ~result["signal"].str.startswith("FILTERED_OUT")
        ]

        if result.empty:
            return pd.DataFrame(columns=output_columns)

        # --------------------------------------------------
        # 10. Standard strategy output
        # --------------------------------------------------

        result["score"] = (
            result["burst_confidence_score"] / 100.0
        ).clip(0.0, 1.0)

        result["details"] = result.apply(
            lambda row: json.dumps(
                {
                    "burst_direction": row["burst_direction"],
                    "squeeze_classification": row[
                        "squeeze_classification"
                    ],
                    "tactical_execution_signal": row[
                        "tactical_execution_signal"
                    ],
                    "confidence_score": int(
                        row["burst_confidence_score"]
                    ),
                    "momentum_1h_pct": row["momentum_1h_pct"],
                    "volume_ratio": row["real_volume_ratio"],
                    "bandwidth_pct": row["bandwidth_pct"],
                    "bandwidth_expansion_velocity": row[
                        "bandwidth_expansion_velocity"
                    ],
                    "bb_position_pct": row["bb_position_pct"],
                    "middle_band_slope_pct": row[
                        "middle_band_slope_pct"
                    ],
                    "rsi": row["rsi_value"],
                },
                default=str,
            ),
            axis=1,
        )

        return result[output_columns].reset_index(drop=True)
