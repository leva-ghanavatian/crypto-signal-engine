import json

import numpy as np
import pandas as pd

from signal_engine.strategies.base import Strategy


class MomentumStrategy(Strategy):
    """
    Detects building momentum and volume surges.

    Implements the logic from 03_momentum_detection.sql.

    The strategy is bullish-only, just like the original SQL query:
    it looks for positive momentum confirmed by volume, while avoiding
    overbought RSI conditions.
    """

    name = "momentum"
    version = "1"
    lookback_rows = 21

    # SQL strategy parameters
    MIN_MOMENTUM_PCT = 0.50
    MAX_RSI_ENTRY = 63.00
    MIN_VOLUME_RATIO = 1.20

    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        output_columns = ["ts", "signal", "score", "details"]
        if indicators.empty:
            return pd.DataFrame(columns=output_columns)

        df = indicators.sort_values("ts").reset_index(drop=True).copy()

        # ---------------------------------------------------------
        # 1. Calculate the volume SMA using the PREVIOUS 20 candles.
        # The current candle must not be included in its own average.
        # ---------------------------------------------------------
        volume_sma_20 = (
            df["volume"]
            .rolling(window=20, min_periods=20)
            .mean()
            .shift(1)
        )

        df["real_volume_ratio"] = (
            df["volume"] / volume_sma_20.replace(0, np.nan)
        )

        # ---------------------------------------------------------
        # 2. Calculate relative ATR.
        # The existing project stores absolute ATR (atr_14),
        # while the SQL query uses normalized ATRr_14.
        # We normalize it by closing price.
        # ---------------------------------------------------------
        df["relative_atr_14"] = (
            df["atr_14"] / df["close"].replace(0, np.nan)
        )

        # ---------------------------------------------------------
        # 3. Determine momentum velocity tier.
        # Priority matters: the strongest condition is checked first.
        # ---------------------------------------------------------
        conditions = [
            (df["price_change_1"] >= 2.0)
            & (df["momentum_acceleration"] > 0),

            (df["price_change_1"] >= 1.0)
            & (df["price_change_2"] > df["price_change_1"]),

            df["price_change_1"] >= 0.5,
        ]

        tiers = [
            "EXPLOSIVE_SURGE",
            "AGGRESSIVE_ACCELERATION",
            "SUSTAINED_STEADY_MOMENTUM",
        ]

        df["momentum_velocity_tier"] = np.select(
            conditions,
            tiers,
            default="LATENT_DRIFT",
        )

        # ---------------------------------------------------------
        # 4. Calculate momentum confidence score (0-100).
        # These weights reproduce the original SQL scoring logic.
        # ---------------------------------------------------------

        # Short-term velocity score
        velocity_score = np.select(
            [
                df["momentum_velocity_tier"] == "EXPLOSIVE_SURGE",
                df["momentum_velocity_tier"] == "AGGRESSIVE_ACCELERATION",
                df["momentum_velocity_tier"] == "SUSTAINED_STEADY_MOMENTUM",
            ],
            [40, 30, 15],
            default=0,
        )

        # Volume confirmation score
        volume_score = np.select(
            [
                df["real_volume_ratio"] >= 1.80,
                df["real_volume_ratio"] >= 1.30,
            ],
            [35, 20],
            default=5,
        )

        # MACD histogram confirmation
        macd_score = np.where(df["macd_hist"] > 0, 15, 0)

        # Relative volatility expansion
        atr_score = np.where(
            df["relative_atr_14"] > 0.02,
            10,
            0,
        )

        df["momentum_confidence_score"] = (
            velocity_score
            + volume_score
            + macd_score
            + atr_score
        )

        # ---------------------------------------------------------
        # 5. Apply the original SQL operational filters.
        # All three conditions must be satisfied.
        # ---------------------------------------------------------
        eligible = (
            (df["price_change_1"] >= self.MIN_MOMENTUM_PCT)
            & (df["real_volume_ratio"] >= self.MIN_VOLUME_RATIO)
            & (df["rsi_14"] <= self.MAX_RSI_ENTRY)
        )

        candidates = df.loc[eligible].copy()

        if candidates.empty:
            return pd.DataFrame(columns=output_columns)

        # ---------------------------------------------------------
        # 6. Determine the tactical execution route.
        # ---------------------------------------------------------
        high_velocity = (
            (candidates["momentum_confidence_score"] >= 75)
            & (candidates["rsi_14"] <= 58.0)
        )

        watch_list = (
            candidates["momentum_confidence_score"] >= 55
        )

        candidates["signal"] = np.select(
            [high_velocity, watch_list],
            ["STRONG_BUY", "BUY"],
            default="NEUTRAL",
        )

        candidates["tactical_execution_route"] = np.select(
            [high_velocity, watch_list],
            [
                "TRIGGER_MARKET_BUY (HIGH_VELOCITY_BREAKOUT)",
                "ADD_TO_MOMENTUM_WATCH_LIST",
            ],
            default="MONITOR_POSTURE",
        )

        # Convert the original 0-100 confidence score to 0-1,
        # matching the Strategy interface.
        candidates["score"] = (
            candidates["momentum_confidence_score"] / 100.0
        )

        # Keep only actionable signals rather than persisting NEUTRAL rows.
        actionable = candidates[candidates["signal"] != "NEUTRAL"].copy()

        if actionable.empty:
            return pd.DataFrame(columns=output_columns)

        # ---------------------------------------------------------
        # 7. Preserve the important metrics in signal details.
        # ---------------------------------------------------------
        detail_columns = [
            "momentum_confidence_score",
            "momentum_velocity_tier",
            "tactical_execution_route",
            "price_change_1",
            "price_change_2",
            "price_change_3",
            "momentum_acceleration",
            "real_volume_ratio",
            "relative_atr_14",
            "rsi_14",
            "macd_hist",
        ]

        def make_details(row: pd.Series) -> str:
            details = {}

            for column in detail_columns:
                value = row[column]

                if pd.notna(value):
                    if isinstance(value, np.generic):
                        value = value.item()

                    details[column] = value

            return json.dumps(details, allow_nan=False)

        actionable["details"] = actionable.apply(
            make_details,
            axis=1,
        )

        return actionable[output_columns].reset_index(drop=True)
