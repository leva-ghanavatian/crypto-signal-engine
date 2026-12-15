import numpy as np
import pandas as pd

from signal_engine.strategies.base import Strategy


class BollingerStrategy(Strategy):
    name = "bollinger"
    version = "1"
    lookback_rows = 20

    MAX_BANDWIDTH_SQUEEZE = 8.50
    MIN_BANDWIDTH_EXPANSION = 0.75
    MIN_MOMENTUM = 0.50
    MIN_VOLUME_RATIO = 1.20

    REQUIRE_RISING_MIDDLE = False
    MIN_MIDDLE_RISE_PCT = 0.15
    EXCLUDE_OVERBOUGHT = True
    SIGNAL_MODE = "ALL"

    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        df = indicators.reset_index(drop=True).copy()

        output_columns = ["ts", "signal", "score", "details"]

        if df.empty:
            return pd.DataFrame(columns=output_columns)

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

        return pd.DataFrame(columns=output_columns)