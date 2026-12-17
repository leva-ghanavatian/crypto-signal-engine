import json

import pandas as pd

from .base import Strategy


class HighGainScannerStrategy(Strategy):
    name = "high_gain_scanner"
    version = "1.0.0"
    lookback_rows = 24

    MIN_1H_MOMENTUM = 0.60
    MIN_VOLUME_RATIO = 1.30
    MAX_RSI_ENTRY = 68.00

    MAX_BANDWIDTH = 8.50

    OUTPUT_COLUMNS = ["ts", "signal", "score", "details"]

    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        if indicators.empty:
            return pd.DataFrame(columns=self.OUTPUT_COLUMNS)

        df = indicators.copy()

        # Canonical database names first, legacy names as fallbacks.
        aliases = {
            "ts": ["ts", "timestamp"],
            "close": ["close"],
            "volume": ["volume"],
            "rsi": ["rsi_14", "rsi", "RSI"],
            "macd_hist": [
                "macd_hist",
                "macd_histogram",
                "MACDh_12_26_9",
            ],
            "momentum_1h": ["price_change_1"],
            "momentum_2h": ["price_change_2"],
            "momentum_3h": ["price_change_3"],
            "acceleration": ["momentum_acceleration"],
            "bb_upper": ["bb_upper", "BBU_20_2.0_2.0"],
            "bb_middle": ["bb_middle", "BBM_20_2.0_2.0"],
            "bb_lower": ["bb_lower", "BBL_20_2.0_2.0"],
        }

        resolved = {}

        for target, candidates in aliases.items():
            column = next(
                (candidate for candidate in candidates if candidate in df.columns),
                None,
            )

            if column is None:
                raise ValueError(
                    f"HighGainScannerStrategy requires column '{target}'. "
                    f"Accepted names: {candidates}"
                )

            resolved[target] = column

        df = df.sort_values(resolved["ts"]).reset_index(drop=True)

        # Convert required numeric columns.
        numeric_fields = [
            "close",
            "volume",
            "rsi",
            "macd_hist",
            "momentum_1h",
            "momentum_2h",
            "momentum_3h",
            "acceleration",
            "bb_upper",
            "bb_middle",
            "bb_lower",
        ]

        for field in numeric_fields:
            df[field] = pd.to_numeric(
                df[resolved[field]],
                errors="coerce",
            )

        df["ts"] = pd.to_numeric(
            df[resolved["ts"]],
            errors="coerce",
        )

        # ---------------------------------------------------------
        # 1. Bollinger bandwidth and position
        # ---------------------------------------------------------

        middle = df["bb_middle"]
        band_width = df["bb_upper"] - df["bb_lower"]

        df["bandwidth_pct"] = band_width / middle.replace(0, float("nan")) * 100

        df["bandwidth_pct"] = df["bandwidth_pct"].fillna(100.0)

        df["bb_position"] = (
            (df["close"] - df["bb_lower"]) / band_width.replace(0, float("nan")) * 100
        ).fillna(50.0)

        # ---------------------------------------------------------
        # 2. Volume ratio
        # ---------------------------------------------------------

        # SQL: average of the previous 20 rows, excluding current row.
        df["volume_sma_20"] = (
            df["volume"].rolling(window=20, min_periods=20).mean().shift(1)
        )

        df["volume_ratio"] = (df["volume"] / df["volume_sma_20"]).where(
            df["volume_sma_20"] > 0, 0.0
        )

        # ---------------------------------------------------------
        # 3. Previous Bollinger bandwidth
        # ---------------------------------------------------------

        df["prev_bandwidth_1"] = df["bandwidth_pct"].shift(1)
        df["prev_bandwidth_2"] = df["bandwidth_pct"].shift(2)

        # ---------------------------------------------------------
        # 4. Volatility posture
        # ---------------------------------------------------------

        active_compression = df["bandwidth_pct"] <= self.MAX_BANDWIDTH

        # Preserve the SQL condition:
        # (previous bandwidth 1 OR previous bandwidth 2 <= 8.5)
        # AND current bandwidth > previous bandwidth 1.
        fresh_breakout = (
            (
                (df["prev_bandwidth_1"] <= self.MAX_BANDWIDTH)
                | (df["prev_bandwidth_2"] <= self.MAX_BANDWIDTH)
            )
            & (df["prev_bandwidth_1"].notna())
            & (df["bandwidth_pct"] > df["prev_bandwidth_1"])
        )

        df["volatility_posture"] = "STANDARD_VOLATILITY_EXPANSION"

        df.loc[
            fresh_breakout,
            "volatility_posture",
        ] = "FRESH_COMPRESSION_BREAKOUT"

        df.loc[
            active_compression,
            "volatility_posture",
        ] = "ACTIVE_COMPRESSION"

        # ---------------------------------------------------------
        # 5. Explosive potential score
        # ---------------------------------------------------------

        # Volume velocity: 5, 20, or 35 points.
        volume_score = pd.Series(5, index=df.index)

        volume_score.loc[df["volume_ratio"] >= 1.4] = 20
        volume_score.loc[df["volume_ratio"] >= 2.0] = 35

        # Volatility posture: 5, 20, or 30 points.
        volatility_score = pd.Series(5, index=df.index)

        volatility_score.loc[active_compression] = 20
        volatility_score.loc[fresh_breakout] = 30

        # Momentum acceleration: 5, 15, or 25 points.
        momentum_score = pd.Series(5, index=df.index)

        positive_acceleration = df["acceleration"] > 0

        momentum_score.loc[(df["momentum_1h"] >= 0.8) & positive_acceleration] = 15

        momentum_score.loc[(df["momentum_1h"] >= 2.0) & positive_acceleration] = 25

        # Trend structure concurrence: 10 points.
        trend_score = ((df["macd_hist"] > 0) & (df["bb_position"] >= 75)).astype(
            int
        ) * 10

        df["explosive_score"] = (
            volume_score + volatility_score + momentum_score + trend_score
        )

        # ---------------------------------------------------------
        # 6. Tactical execution route
        # ---------------------------------------------------------

        df["signal"] = "MONITOR_POSTURE"

        df.loc[
            active_compression,
            "signal",
        ] = "PLACEMENT_ALERT_WATCH (COILING_ENERGY)"

        df.loc[
            df["explosive_score"] >= 60,
            "signal",
        ] = "STRATEGIC_LIMIT_ENTRY (ACCELERATING_MOMENTUM)"

        df.loc[
            (df["explosive_score"] >= 75) & (df["rsi"] <= 60.0),
            "signal",
        ] = "URGENT_MARKET_BUY (HIGH_GAIN_BREAKOUT)"

        # ---------------------------------------------------------
        # 7. Suggested take-profit and stop-loss
        # ---------------------------------------------------------

        df["take_profit"] = "TP1: +6% | TP2: +10% | TP3: +14%"

        df.loc[
            df["explosive_score"] >= 75,
            "take_profit",
        ] = "TP1: +10% | TP2: +15% | TP3: +22%"

        df["stop_loss"] = "-3.0%"

        df.loc[
            df["acceleration"] > 0.5,
            "stop_loss",
        ] = "-4.5%"

        # ---------------------------------------------------------
        # 8. Final screening conditions
        # ---------------------------------------------------------

        # Every candle is judged on its own data. The original SQL only scanned
        # "the last four hours", which made the result depend on where the window
        # ended; that screening is now the notifier's freshness cap (max_age_candles).
        eligible = (
            (df["momentum_1h"] >= self.MIN_1H_MOMENTUM)
            & (df["volume_ratio"] >= self.MIN_VOLUME_RATIO)
            & (df["rsi"] <= self.MAX_RSI_ENTRY)
            & (df["signal"] != "MONITOR_POSTURE")
        )

        result = df.loc[eligible].copy()

        if result.empty:
            return pd.DataFrame(columns=self.OUTPUT_COLUMNS)

        # ---------------------------------------------------------
        # 9. Build strategy output
        # ---------------------------------------------------------

        output_rows = []

        for _, row in result.iterrows():
            details = {
                "strategy": self.name,
                "explosive_potential_score": int(row["explosive_score"]),
                "volatility_posture": row["volatility_posture"],
                "momentum_1h_pct": round(float(row["momentum_1h"]), 2),
                "momentum_2h_pct": round(float(row["momentum_2h"]), 2),
                "momentum_3h_pct": round(float(row["momentum_3h"]), 2),
                "volume_ratio": round(float(row["volume_ratio"]), 2),
                "acceleration_vector": round(float(row["acceleration"]), 2),
                "bandwidth_pct": round(float(row["bandwidth_pct"]), 2),
                "bb_position": round(float(row["bb_position"]), 1),
                "rsi": round(float(row["rsi"]), 1),
                "macd_hist": round(float(row["macd_hist"]), 4),
                "take_profit": row["take_profit"],
                "stop_loss": row["stop_loss"],
            }

            output_rows.append(
                {
                    "ts": row["ts"],
                    "signal": row["signal"],
                    "score": float(row["explosive_score"]) / 100.0,
                    "details": json.dumps(details),
                }
            )

        return pd.DataFrame(
            output_rows,
            columns=self.OUTPUT_COLUMNS,
        )
