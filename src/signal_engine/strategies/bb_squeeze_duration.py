import json

import numpy as np
import pandas as pd

from signal_engine.strategies.base import Strategy


class BollingerSqueezeDurationStrategy(Strategy):
    """
    Detects prolonged Bollinger Band squeezes and monitors
    the market during the active squeeze and shortly after it ends.

    Calculates a structural score based on:
    - Squeeze duration
    - Band compression
    - Breakout momentum
    - Volume confirmation
    - Middle-band trend
    """

    name = "bb_squeeze_duration"
    version = "1"
    lookback_rows = 168

    MIN_SQUEEZE_HOURS = 10
    MAX_BANDWIDTH_PCT = 8.50
    MAX_HOURS_SINCE_EXIT = 4
    # A squeeze is measured over its most recent MAX_TRACKED_HOURS candles. Must stay
    # <= lookback_rows - MAX_HOURS_SINCE_EXIT - 21 so the hourly window and a full run agree.
    MAX_TRACKED_HOURS = 144

    OUTPUT_COLUMNS = ["ts", "signal", "score", "details"]

    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        if indicators.empty:
            return pd.DataFrame(columns=self.OUTPUT_COLUMNS)

        df = indicators.copy()

        # --------------------------------------------------
        # 1. Resolve input columns
        # --------------------------------------------------

        columns = {str(col).lower(): col for col in df.columns}

        def get_column(*names):
            for name in names:
                if name.lower() in columns:
                    return df[columns[name.lower()]]

            raise ValueError(
                f"{self.name}: missing required column. "
                f"Expected one of: {names}"
            )

        df["ts"] = get_column("ts", "timestamp")
        df["close"] = get_column("close")
        df["volume"] = get_column("volume")
        df["rsi"] = get_column("rsi_14", "rsi", "RSI")
        df["macd_histogram"] = get_column(
            "macd_hist",
            "MACDh_12_26_9",
        )
        df["price_change_1"] = get_column("price_change_1")

        df["bb_middle"] = get_column(
            "bb_middle",
            "BBM_20_2.0_2.0",
        )
        df["bb_upper"] = get_column(
            "bb_upper",
            "BBU_20_2.0_2.0",
        )
        df["bb_lower"] = get_column(
            "bb_lower",
            "BBL_20_2.0_2.0",
        )

        df = df.sort_values("ts").reset_index(drop=True)

        # Convert indicator values to numeric.
        numeric_columns = [
            "close",
            "volume",
            "rsi",
            "macd_histogram",
            "price_change_1",
            "bb_middle",
            "bb_upper",
            "bb_lower",
        ]

        for column in numeric_columns:
            df[column] = pd.to_numeric(
                df[column],
                errors="coerce",
            )

        # Exclude incomplete indicator rows.
        df = df.dropna(
            subset=["ts"] + numeric_columns
        ).reset_index(drop=True)

        if df.empty:
            return pd.DataFrame(columns=self.OUTPUT_COLUMNS)

        # --------------------------------------------------
        # 2. Per-candle features
        #    No window cut-off: every candle is judged only on rows <= itself.
        # --------------------------------------------------

        df["bandwidth_pct"] = np.where(
            df["bb_middle"] > 0,
            ((df["bb_upper"] - df["bb_lower"]) / df["bb_middle"]) * 100,
            100.0,
        )
        df["bandwidth_pct"] = df["bandwidth_pct"].round(2)

        # Average of the previous 20 candles, excluding the current one.
        df["true_volume_sma_20"] = (
            df["volume"].rolling(window=20, min_periods=20).mean().shift(1)
        )
        df["volume_ratio"] = np.where(
            df["true_volume_sma_20"] > 0,
            df["volume"] / df["true_volume_sma_20"],
            0.0,
        )

        band_width = df["bb_upper"] - df["bb_lower"]
        df["bb_position"] = np.where(
            band_width > 0,
            ((df["close"] - df["bb_lower"]) / band_width) * 100,
            50.0,
        )
        df["bb_position"] = df["bb_position"].round(1)

        df["is_squeeze"] = df["bandwidth_pct"] <= self.MAX_BANDWIDTH_PCT

        # Consecutive squeeze candles ending at each candle (0 outside a squeeze).
        run_id = df["is_squeeze"].ne(df["is_squeeze"].shift()).cumsum()
        df["run_len"] = (
            (df.groupby(run_id).cumcount() + 1).where(df["is_squeeze"], 0)
        )

        # --------------------------------------------------
        # 3. Judge every candle on what was known at that candle
        # --------------------------------------------------

        ts = df["ts"].to_numpy()
        is_squeeze = df["is_squeeze"].to_numpy()
        run_len = df["run_len"].to_numpy()

        results = []

        for i in range(len(df)):
            found = self._find_squeeze(i, ts, is_squeeze, run_len)

            if found is None:
                continue

            end, lifecycle_state = found

            # Statistics of the squeeze as it stood at its last candle.
            # Capped so a window of lookback_rows candles sees the same
            # candles a full-history run would use.
            hours = min(int(run_len[end]), self.MAX_TRACKED_HOURS)
            island = df.iloc[end - hours + 1: end + 1]

            results.append(
                self._build_row(df.iloc[i], island, lifecycle_state)
            )

        if not results:
            return pd.DataFrame(columns=self.OUTPUT_COLUMNS)

        return pd.DataFrame(results, columns=self.OUTPUT_COLUMNS)

    def _find_squeeze(self, i, ts, is_squeeze, run_len):
        """Return (index of the squeeze's last candle, lifecycle state) for candle i, or None.

        ACTIVE_SQUEEZE: candle i is inside a squeeze that has lasted long enough.
        POST_SQUEEZE_WINDOW: a long squeeze ended within MAX_HOURS_SINCE_EXIT before i.
        """
        if is_squeeze[i] and run_len[i] >= self.MIN_SQUEEZE_HOURS:
            return i, "ACTIVE_SQUEEZE"

        for j in range(i - 1, -1, -1):
            if ts[i] - ts[j] > self.MAX_HOURS_SINCE_EXIT * 3600:
                break

            if (
                is_squeeze[j]
                and not is_squeeze[j + 1]
                and run_len[j] >= self.MIN_SQUEEZE_HOURS
            ):
                return j, "POST_SQUEEZE_WINDOW"

        return None

    def _build_row(self, current, island, lifecycle_state):
        """Score one candle against its squeeze and build the output row."""

        squeeze_hours = len(island)
        squeeze_start = island["ts"].iloc[0]
        squeeze_end = island["ts"].iloc[-1]
        start_node = island.iloc[0]
        end_node = island.iloc[-1]

        avg_bandwidth = island["bandwidth_pct"].mean()
        min_bandwidth = island["bandwidth_pct"].min()
        avg_bb_position = island["bb_position"].mean()
        avg_momentum = island["price_change_1"].mean()
        avg_volume_ratio = np.mean(
            np.where(
                island["true_volume_sma_20"] > 0,
                island["volume_ratio"],
                1.0,
            )
        )

        if start_node["bb_middle"] > 0:
            middle_band_trend_pct = (
                (end_node["bb_middle"] - start_node["bb_middle"])
                / start_node["bb_middle"]
            ) * 100
        else:
            middle_band_trend_pct = 0.0

        signal = (
            "ACTIVE_SQUEEZE"
            if lifecycle_state == "ACTIVE_SQUEEZE"
            else "POST_SQUEEZE"
        )

        if current["true_volume_sma_20"] > 0:
            current_volume_ratio = current["volume_ratio"]
        else:
            current_volume_ratio = 0.0

        bandwidth_expansion_rate = current["bandwidth_pct"] - min_bandwidth

        # Structural explosive score (0-100).
        if squeeze_hours >= 48:
            tension_score = 35
        elif squeeze_hours >= 24:
            tension_score = 25
        elif squeeze_hours >= 12:
            tension_score = 15
        else:
            tension_score = 5

        if min_bandwidth < 4.0:
            compression_score = 25
        elif min_bandwidth < 6.5:
            compression_score = 15
        else:
            compression_score = 5

        active_momentum = current["price_change_1"]

        if active_momentum >= 1.5 and current_volume_ratio >= 1.5:
            breakout_force_score = 30
        elif active_momentum >= 0.6 and current_volume_ratio >= 1.1:
            breakout_force_score = 15
        else:
            breakout_force_score = 0

        structural_drift_score = 10 if middle_band_trend_pct > 0.5 else 0

        structural_score = (
            tension_score
            + compression_score
            + breakout_force_score
            + structural_drift_score
        )

        details = {
            "lifecycle_state": lifecycle_state,
            "squeeze_start": str(squeeze_start),
            "squeeze_end": str(squeeze_end),
            "squeeze_hours": int(squeeze_hours),
            "avg_bandwidth": round(float(avg_bandwidth), 2),
            "min_bandwidth": round(float(min_bandwidth), 2),
            "avg_bb_position": round(float(avg_bb_position), 2),
            "avg_momentum": round(float(avg_momentum), 2),
            "avg_volume_ratio": round(float(avg_volume_ratio), 2),
            "current_market_price": float(current["close"]),
            "current_bandwidth": float(current["bandwidth_pct"]),
            "current_bb_position": float(current["bb_position"]),
            "active_1h_momentum": float(active_momentum),
            "current_rsi": float(current["rsi"]),
            "current_macd_hist": float(current["macd_histogram"]),
            "current_volume_ratio": float(current_volume_ratio),
            "middle_band_trend_pct": round(float(middle_band_trend_pct), 2),
            "bandwidth_expansion_rate": round(float(bandwidth_expansion_rate), 2),
            "score_components": {
                "squeeze_tension": tension_score,
                "compression_tightness": compression_score,
                "breakout_force": breakout_force_score,
                "structural_drift": structural_drift_score,
            },
            "structural_explosive_score": structural_score,
        }

        return {
            "ts": current["ts"],
            "signal": signal,
            "score": structural_score / 100.0,
            "details": json.dumps(details, default=str),
        }
