"""Master multi-indicator aggregation based on 12_master_signal_aggregator.sql.

Five modules (momentum, Bollinger, MACD, oversold, divergence) each score every candle.
A module's evidence keeps counting for LOOKBACK_HOURS after it fired, weighted down with
its age. The master score is the sum of the strongest decayed evidence of each module,
so signals that fire a few candles apart can still converge into one strong signal.

Every candle is judged only on candles <= itself.
"""

import json

import numpy as np
import pandas as pd

from .base import Strategy

MODULES = ("momentum", "bollinger", "macd", "oversold", "divergence")


class MasterSignalAggregatorStrategy(Strategy):
    name = "master_signal_aggregator"
    version = "1"       # v1 scored each candle alone and decayed by distance to the window end
    lookback_rows = 78

    LOOKBACK_HOURS = 6  # how long a module's evidence keeps counting

    MAX_RSI = 65.0
    MIN_VOLUME_RATIO = 1.15
    MIN_MASTER_SCORE = 40

    WEIGHT_MOMENTUM = 1.00
    WEIGHT_BB = 1.20
    WEIGHT_MACD = 1.10
    WEIGHT_OVERSOLD = 1.25
    WEIGHT_DIVERGENCE = 1.40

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
    def _decay(age_hours):
        """Weight of evidence that is `age_hours` old (NaN ages are masked by the caller)."""
        arr = np.asarray(age_hours, dtype=float)
        return np.select([arr <= 1, arr <= 3], [1.00, 0.85], default=0.65)

    def _evidence(self, ts: pd.Series, scores: pd.DataFrame, bar_seconds: float):
        """Per module, the strongest decayed score within the last LOOKBACK_HOURS.

        Returns (decayed value, undecayed score, age in hours), each shaped like `scores`.
        The strongest wins by magnitude, so a fresh bearish MACD cross outweighs an old bullish one.
        """
        value = pd.DataFrame(0.0, index=scores.index, columns=scores.columns)
        raw = value.copy()
        age = pd.DataFrame(np.nan, index=scores.index, columns=scores.columns)
        hours_per_bar = bar_seconds / 3600.0

        for k in range(self.LOOKBACK_HOURS + 1):
            age_hours = ((ts - ts.shift(k)) / bar_seconds) * hours_per_bar
            in_window = age_hours <= self.LOOKBACK_HOURS            # False for NaN
            decay = pd.Series(self._decay(age_hours.to_numpy()), index=ts.index)

            for name in scores.columns:
                past = scores[name].shift(k)
                decayed = np.trunc(past * decay)
                better = in_window & (past != 0) & (decayed.abs() > value[name].abs())

                value.loc[better, name] = decayed[better]
                raw.loc[better, name] = past[better]
                age.loc[better, name] = age_hours[better]

        return value, raw, age

    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        columns = ["ts", "signal", "score", "details"]

        if indicators.empty:
            return pd.DataFrame(columns=columns)

        df = indicators.sort_values("ts").reset_index(drop=True).copy()

        def get_column(*names):
            """Read a canonical indicator column, with legacy-name fallbacks."""
            for name in names:
                if name in df.columns:
                    return pd.to_numeric(df[name], errors="coerce")

            raise ValueError(
                f"MasterSignalAggregatorStrategy requires one of: {names}"
            )

        ts = get_column("ts")
        close = get_column("close")
        low = get_column("low")
        volume = get_column("volume")

        # Canonical names from indicator_values.
        rsi = get_column("rsi_14", "RSI", "rsi")

        macd = get_column("macd", "MACD_12_26_9", "macd_line")
        macd_signal = get_column(
            "macd_signal", "MACDs_12_26_9", "signal_line"
        )
        histogram = get_column("macd_hist", "MACDh_12_26_9")

        momentum = get_column("price_change_1")
        acceleration = get_column("momentum_acceleration")

        bb_middle = get_column("bb_middle", "BBM_20_2.0_2.0")
        bb_upper = get_column("bb_upper", "BBU_20_2.0_2.0")
        bb_lower = get_column("bb_lower", "BBL_20_2.0_2.0")

        # SQL uses the previous 20 candles, excluding the current candle.
        volume_sma = volume.shift(1).rolling(20, min_periods=20).mean()

        bandwidth = pd.Series(100.0, index=df.index)
        valid_middle = bb_middle > 0
        bandwidth.loc[valid_middle] = (
            (bb_upper.loc[valid_middle] - bb_lower.loc[valid_middle])
            / bb_middle.loc[valid_middle]
            * 100
        )

        bb_position = pd.Series(50.0, index=df.index)
        band_width = bb_upper - bb_lower
        valid_band = band_width > 0
        bb_position.loc[valid_band] = (
            (close.loc[valid_band] - bb_lower.loc[valid_band])
            / band_width.loc[valid_band]
            * 100
        )

        volume_ratio = pd.Series(0.0, index=df.index)
        valid_volume = volume_sma > 0
        volume_ratio.loc[valid_volume] = (
            volume.loc[valid_volume] / volume_sma.loc[valid_volume]
        )

        previous_macd = macd.shift(1)
        previous_signal = macd_signal.shift(1)
        previous_histogram = histogram.shift(1)

        # A candle takes part only if its core inputs exist.
        valid = (
            ts.notna()
            & close.notna()
            & rsi.notna()
            & momentum.notna()
            & bandwidth.notna()
            & volume_ratio.notna()
        )

        # ---------------------------------------------------------
        # Module scores for every candle (comparisons with NaN are False)
        # ---------------------------------------------------------

        # MODULE 1: MOMENTUM
        momentum_score = np.select(
            [(momentum >= 1.5) & (acceleration > 0), momentum >= 0.75],
            [40, 20],
            default=0,
        )

        # MODULE 2: BOLLINGER
        bb_score = np.select(
            [
                bb_upper.notna() & (close >= bb_upper) & (bandwidth < 10.0),
                bandwidth <= 6.50,
            ],
            [50, 30],
            default=0,
        )

        # MODULE 3: MACD
        crossed_up = (previous_macd <= previous_signal) & (macd > macd_signal)
        crossed_down = (previous_macd >= previous_signal) & (macd < macd_signal)

        macd_score = np.select(
            [
                crossed_up & (macd < 0),
                crossed_up,
                (histogram > previous_histogram) & (histogram > 0),
                crossed_down,
            ],
            [45, 30, 15, -35],
            default=0,
        )

        # MODULE 4: OVERSOLD
        oversold_score = np.select(
            [(rsi < 25) & (histogram > previous_histogram), rsi < 32],
            [45, 25],
            default=0,
        )

        # MODULE 5: STRUCTURAL DIVERGENCE
        # A three-left / three-right pivot is confirmed three candles later, so at
        # candle i the pivot is candle i - 3 and its window ends at i (no look-ahead).
        pivot_low = low.rolling(window=7, center=True, min_periods=7).min()

        divergence_hit = (
            (low.shift(3) == pivot_low.shift(3))
            & (rsi.shift(3) > rsi.shift(4))
            & (momentum.shift(3) > 0)
        )
        divergence_score = np.where(divergence_hit, 55, 0)

        # Weights, truncated toward zero like int() in the SQL port.
        scores = pd.DataFrame(
            {
                "momentum": np.trunc(momentum_score * self.WEIGHT_MOMENTUM),
                "bollinger": np.trunc(bb_score * self.WEIGHT_BB),
                "macd": np.trunc(macd_score * self.WEIGHT_MACD),
                "oversold": np.trunc(oversold_score * self.WEIGHT_OVERSOLD),
                "divergence": np.trunc(divergence_score * self.WEIGHT_DIVERGENCE),
            },
            index=df.index,
        ).where(valid, 0.0)

        # ---------------------------------------------------------
        # Temporal evidence: strongest decayed score of each module
        # ---------------------------------------------------------

        bar_seconds = self._infer_bar_seconds(ts)
        value, raw, age = self._evidence(ts, scores[list(MODULES)], bar_seconds)

        master = value.sum(axis=1).astype(int)
        raw_master = raw.sum(axis=1).astype(int)

        active_count = (
            (raw["momentum"] > 0).astype(int)
            + (raw["bollinger"] > 20).astype(int)
            + (raw["macd"] > 0).astype(int)
            + (raw["oversold"] > 0).astype(int)
            + (raw["divergence"] > 0).astype(int)
        )

        # Age of the freshest positive evidence (0 = a module fires on this candle).
        freshest = age.where(raw > 0).min(axis=1)

        # GLOBAL FILTERS use the current candle.
        eligible = (
            valid
            & (rsi <= self.MAX_RSI)
            & (volume_ratio >= self.MIN_VOLUME_RATIO)
            & (master >= self.MIN_MASTER_SCORE)
        )

        results = []

        for i in np.flatnonzero(eligible.to_numpy()):
            master_score = int(master.iloc[i])
            count = int(active_count.iloc[i])
            hours_ago = float(freshest.iloc[i]) if pd.notna(freshest.iloc[i]) else 0.0
            decay_val = float(self._decay([hours_ago])[0])

            # MASTER EXECUTION SIGNAL
            if master_score >= 110 and count >= 4:
                action = "STRONG_CONVERGENCE_BUY"
            elif master_score >= 70 and count >= 2:
                action = "VALIDATED_MASTER_BUY"
            else:
                action = "LATENT_WATCH_TARGET"

            details = {
                "master_score": master_score,
                "raw_master_score": int(raw_master.iloc[i]),
                "active_indicators_count": count,
                "hours_ago": round(hours_ago, 2),
                "decay_multiplier": decay_val,
                "subsystem_scores": {
                    name: int(value[name].iloc[i]) for name in MODULES
                },
                "evidence_age_hours": {
                    name: (
                        round(float(age[name].iloc[i]), 2)
                        if pd.notna(age[name].iloc[i]) else None
                    )
                    for name in MODULES
                },
                "momentum_1h_pct": round(float(momentum.iloc[i]), 2),
                "volume_ratio": round(float(volume_ratio.iloc[i]), 2),
                "rsi": round(float(rsi.iloc[i]), 2),
                "bandwidth_pct": round(float(bandwidth.iloc[i]), 2),
                "bb_position_pct": round(float(bb_position.iloc[i]), 2),
                "current_price": float(close.iloc[i]),
            }

            # The strategy contract requires a score in [-1, +1].
            normalized_score = max(-1.0, min(1.0, master_score / 150.0))

            results.append({
                "ts": ts.iloc[i],
                "signal": action,
                "score": normalized_score,
                "details": json.dumps(details),
            })

        return pd.DataFrame(results, columns=columns)
