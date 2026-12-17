import json

import pandas as pd

from .base import Strategy


class DivergenceDetectionStrategy(Strategy):
    """
    Detects regular and hidden bullish/bearish divergences.

    Based on 10_divergence_detection.sql.

    A pivot is evaluated only after its right-hand confirmation candles
    have arrived. Signals are therefore emitted at confirmation time,
    avoiding the use of future candles in backtesting.
    """

    name = "divergence_detection"
    version = "1.0"

    # Four days of SQL history buffer, plus enough room for pivot confirmation.
    lookback_rows = 128

    PIVOT_STRENGTH = 3
    MAX_LOOKBACK_BARS = 24
    MIN_DIVERGENCE_STRENGTH = 55
    VOLUME_PERIOD = 20
    ACTIVE_WINDOW_BARS = 48

    def __init__(
        self,
        direction: str = "BULLISH",
        divergence_class: str = "ALL",
    ) -> None:
        direction = direction.upper()
        divergence_class = divergence_class.upper()

        if direction not in {"BULLISH", "BEARISH", "ALL"}:
            raise ValueError(
                "direction must be BULLISH, BEARISH, or ALL"
            )

        if divergence_class not in {"REGULAR", "HIDDEN", "ALL"}:
            raise ValueError(
                "divergence_class must be REGULAR, HIDDEN, or ALL"
            )

        self.direction = direction
        self.divergence_class = divergence_class

    @staticmethod
    def _infer_bar_seconds(ts_series: pd.Series) -> float:
        """Infer candle duration in seconds from timestamps, defaulting to 1h."""
        clean = ts_series.dropna()
        if len(clean) < 2:
            return 3600.0
        diffs = clean.diff().dropna()
        positive = diffs[diffs > 0]
        if positive.empty:
            return 3600.0
        return float(positive.median())

    @staticmethod
    def _get_column(
        df: pd.DataFrame,
        *names: str,
    ) -> pd.Series:
        """Return the first available column, converted to numeric."""

        for name in names:
            if name in df.columns:
                return pd.to_numeric(df[name], errors="coerce")

        raise ValueError(
            f"DivergenceDetectionStrategy requires one of: {names}"
        )

    @staticmethod
    def _to_float(value):
        """Convert a value to a JSON-safe float or None."""

        if pd.isna(value):
            return None

        return float(value)

    def _matches_filters(self, divergence: str) -> bool:
        """Apply the direction and divergence-class filters."""

        if self.direction != "ALL":
            if not divergence.endswith(self.direction):
                return False

        if self.divergence_class != "ALL":
            if not divergence.startswith(self.divergence_class):
                return False

        return True

    def _fresh_pivot(self, pivot, reference_ts, bar_seconds: float):
        """Return the pivot only if it is within ACTIVE_WINDOW_BARS of reference_ts."""

        if pivot is None:
            return None

        if reference_ts - pivot["ts"] > self.ACTIVE_WINDOW_BARS * bar_seconds:
            return None

        return pivot

    @staticmethod
    def _calculate_primary_source(
        current_rsi,
        current_macd,
        previous_low,
        previous_high,
    ) -> str:
        """
        Reproduce the SQL primary_indicator_source CASE.

        Important: previous_low and previous_high must refer to the
        pivots that existed BEFORE processing the current pivot.
        """

        previous_low_rsi = (
            previous_low["rsi"]
            if previous_low is not None
            else float("nan")
        )

        previous_high_rsi = (
            previous_high["rsi"]
            if previous_high is not None
            else float("nan")
        )

        previous_low_macd = (
            previous_low["macd"]
            if previous_low is not None
            else float("nan")
        )

        previous_high_macd = (
            previous_high["macd"]
            if previous_high is not None
            else float("nan")
        )

        if (
            current_rsi > previous_low_rsi
            and current_rsi < previous_high_rsi
        ):
            return "RSI"

        if (
            current_macd > previous_low_macd
            and current_macd < previous_high_macd
        ):
            return "MACD"

        return "BOTH"

    def _calculate_confidence_score(
        self,
        divergence: str,
        primary_source: str,
        pivot_distance_bars: int,
        volume_ratio: float,
    ) -> int:
        """Reproduce the SQL divergence confidence score."""

        score = (
            45
            if divergence in {
                "REGULAR_BULLISH",
                "REGULAR_BEARISH",
            }
            else 35
        )

        score += 25 if primary_source == "BOTH" else 10

        if 6 <= pivot_distance_bars <= 18:
            score += 20
        elif pivot_distance_bars > 0:
            score += 10

        if (
            volume_ratio >= 1.4
            and divergence.endswith("BULLISH")
        ):
            score += 10

        return score

    @staticmethod
    def _get_tactical_action(
        divergence: str,
        score: int,
    ) -> str:
        """Reproduce the SQL tactical_action CASE."""

        if (
            divergence == "REGULAR_BULLISH"
            and score >= 75
        ):
            return "STRONG_BUY_REVERSAL"

        if (
            divergence == "HIDDEN_BULLISH"
            and score >= 65
        ):
            return "BUY_TREND_CONTINUATION"

        if (
            divergence == "REGULAR_BEARISH"
            and score >= 75
        ):
            return "STRONG_SHORT_REVERSAL"

        if divergence.endswith("BULLISH"):
            return "TACTICAL_LONGS_WATCH"

        return "TACTICAL_SHORTS_WATCH"

    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        output_columns = [
            "ts",
            "signal",
            "score",
            "details",
        ]

        if indicators.empty:
            return pd.DataFrame(columns=output_columns)

        df = indicators.copy()

        # Chronological order is essential for pivot detection.
        df = df.sort_values("ts").reset_index(drop=True)

        # Resolve indicator names used by different parts of the project.
        ts = self._get_column(df, "ts", "timestamp")
        low = self._get_column(df, "low")
        high = self._get_column(df, "high")
        close = self._get_column(df, "close")
        volume = self._get_column(df, "volume")

        rsi = self._get_column(
            df,
            "RSI",
            "rsi",
            "rsi_14",
        ).round(2)

        macd_hist = self._get_column(
            df,
            "MACDh_12_26_9",
            "macd_hist",
        ).round(4)

        momentum = self._get_column(
            df,
            "price_change_1",
            "momentum_1h_pct",
        )

        # SQL equivalent:
        # AVG(volume) OVER (
        #     ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING
        # )
        #
        # shift(1) excludes the current candle.
        volume_sma = (
            volume
            .shift(1)
            .rolling(
                self.VOLUME_PERIOD,
                min_periods=self.VOLUME_PERIOD,
            )
            .mean()
        )

        if ts.dropna().empty:
            return pd.DataFrame(columns=output_columns)

        bar_seconds = self._infer_bar_seconds(ts)
        previous_low_pivot = None
        previous_high_pivot = None

        results = []
        strength = self.PIVOT_STRENGTH

        # A pivot requires three candles on both sides.
        # Its confirmation timestamp is three candles after its pivot.
        for confirmation_index in range(
            strength * 2,
            len(df),
        ):
            pivot_index = confirmation_index - strength

            left = pivot_index - strength
            right = pivot_index + strength + 1

            window_low = low.iloc[left:right]
            window_high = high.iloc[left:right]

            pivot_low = low.iloc[pivot_index]
            pivot_high = high.iloc[pivot_index]

            is_swing_low = (
                pd.notna(pivot_low)
                and pivot_low == window_low.min()
            )

            is_swing_high = (
                pd.notna(pivot_high)
                and pivot_high == window_high.max()
            )

            if not is_swing_low and not is_swing_high:
                continue

            pivot_ts = ts.iloc[pivot_index]
            confirmation_ts = ts.iloc[confirmation_index]

            if pd.isna(pivot_ts) or pd.isna(confirmation_ts):
                continue

            current_rsi = rsi.iloc[pivot_index]
            current_macd = macd_hist.iloc[pivot_index]

            # Preserve the previous pivots before updating either one.
            # These are the values SQL's LAG expressions would return.
            previous_low = self._fresh_pivot(
                previous_low_pivot,
                confirmation_ts,
                bar_seconds,
            )
            previous_high = self._fresh_pivot(
                previous_high_pivot,
                confirmation_ts,
                bar_seconds,
            )

            divergence = None
            pivot_distance_bars = 0

            # SQL CASE checks swing lows before swing highs.
            if is_swing_low and previous_low is not None:
                pivot_distance_bars = int(
                    round((pivot_ts - previous_low["ts"]) / bar_seconds)
                )

                if (
                    pivot_distance_bars <= self.MAX_LOOKBACK_BARS
                    and pivot_low < previous_low["price"]
                    and (
                        current_rsi > previous_low["rsi"]
                        or current_macd > previous_low["macd"]
                    )
                ):
                    divergence = "REGULAR_BULLISH"

                elif (
                    pivot_distance_bars <= self.MAX_LOOKBACK_BARS
                    and pivot_low > previous_low["price"]
                    and (
                        current_rsi < previous_low["rsi"]
                        or current_macd < previous_low["macd"]
                    )
                ):
                    divergence = "HIDDEN_BULLISH"

            elif is_swing_high and previous_high is not None:
                pivot_distance_bars = int(
                    round((pivot_ts - previous_high["ts"]) / bar_seconds)
                )

                if (
                    pivot_distance_bars <= self.MAX_LOOKBACK_BARS
                    and pivot_high > previous_high["price"]
                    and (
                        current_rsi < previous_high["rsi"]
                        or current_macd < previous_high["macd"]
                    )
                ):
                    divergence = "REGULAR_BEARISH"

                elif (
                    pivot_distance_bars <= self.MAX_LOOKBACK_BARS
                    and pivot_high < previous_high["price"]
                    and (
                        current_rsi > previous_high["rsi"]
                        or current_macd > previous_high["macd"]
                    )
                ):
                    divergence = "HIDDEN_BEARISH"

            # Determine the SQL primary indicator source using the
            # previous low/high pivots, not the current pivot.
            primary_source = self._calculate_primary_source(
                current_rsi,
                current_macd,
                previous_low,
                previous_high,
            )

            # Update pivot registries after classification.
            # SQL calculates the LAG values before using the current row.
            if is_swing_low:
                previous_low_pivot = {
                    "ts": pivot_ts,
                    "price": pivot_low,
                    "rsi": current_rsi,
                    "macd": current_macd,
                }

            if is_swing_high:
                previous_high_pivot = {
                    "ts": pivot_ts,
                    "price": pivot_high,
                    "rsi": current_rsi,
                    "macd": current_macd,
                }

            if divergence is None:
                continue

            if not self._matches_filters(divergence):
                continue

            avg_volume = volume_sma.iloc[pivot_index]
            current_volume = volume.iloc[pivot_index]

            if (
                pd.notna(avg_volume)
                and avg_volume > 0
                and pd.notna(current_volume)
            ):
                volume_ratio = round(
                    current_volume / avg_volume,
                    2,
                )
            else:
                volume_ratio = 0.0

            score = self._calculate_confidence_score(
                divergence=divergence,
                primary_source=primary_source,
                pivot_distance_bars=pivot_distance_bars,
                volume_ratio=volume_ratio,
            )

            if score < self.MIN_DIVERGENCE_STRENGTH:
                continue

            tactical_action = self._get_tactical_action(
                divergence,
                score,
            )

            details = {
                "divergence": divergence,
                "tactical_action": tactical_action,
                "confidence_score": score,
                "pivot_timestamp": int(pivot_ts),
                "pivot_distance_bars": pivot_distance_bars,
                "pivot_distance_hours": round(
                    pivot_distance_bars * (bar_seconds / 3600.0), 2
                ),
                "confirmation_timestamp": int(confirmation_ts),
                "verification_source": primary_source,
                "momentum_1h_pct": self._to_float(
                    momentum.iloc[pivot_index]
                ),
                "volume_ratio": volume_ratio,
                "rsi": self._to_float(current_rsi),
                "macd_hist": self._to_float(current_macd),
                "pivot_price": self._to_float(
                    close.iloc[pivot_index]
                ),
            }

            signal = (
                "BUY"
                if divergence.endswith("BULLISH")
                else "SELL"
            )

            signed_score = score / 100.0

            if divergence.endswith("BEARISH"):
                signed_score = -signed_score

            results.append({
                "ts": confirmation_ts,
                "signal": signal,
                "score": signed_score,
                "details": json.dumps(details),
            })

        return pd.DataFrame(
            results,
            columns=output_columns,
        )
