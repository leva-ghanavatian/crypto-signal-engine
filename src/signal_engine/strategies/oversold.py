import json

import numpy as np
import pandas as pd

from .base import Strategy


class OversoldStrategy(Strategy):
    """Detects oversold bounce/recovery setups and watch-list candidates."""

    name = "oversold"
    version = "1"
    lookback_rows = 25

    def __init__(
        self,
        rsi_min: float = 20.0,
        rsi_max: float = 40.0,
        min_price_change_pct: float = 0.3,
        require_histogram_improving: bool = True,
        min_volume_ratio: float = 1.2,
        min_adx: float = 15.0,
        require_above_ema50: bool = False,
        require_rising_rsi: bool = False,
        require_higher_low: bool = False,
        cooldown_bars: int = 1,
        volume_period: int = 20,
        emit_watch: bool = True,
    ) -> None:
        self.rsi_min = float(rsi_min)
        self.rsi_max = float(rsi_max)
        self.min_price_change_pct = float(min_price_change_pct)
        self.require_histogram_improving = bool(require_histogram_improving)
        self.min_volume_ratio = float(min_volume_ratio)
        self.min_adx = float(min_adx)
        self.require_above_ema50 = bool(require_above_ema50)
        self.require_rising_rsi = bool(require_rising_rsi)
        self.require_higher_low = bool(require_higher_low)
        self.cooldown_bars = max(0, int(cooldown_bars))
        self.volume_period = max(1, int(volume_period))
        self.emit_watch = bool(emit_watch)

    @staticmethod
    def _opt_col(df: pd.DataFrame, *names: str) -> pd.Series | None:
        for name in names:
            if name in df.columns:
                return pd.to_numeric(df[name], errors="coerce")
        return None

    @staticmethod
    def _req_col(df: pd.DataFrame, *names: str) -> pd.Series:
        col = OversoldStrategy._opt_col(df, *names)
        if col is None:
            raise ValueError(f"OversoldStrategy requires one of: {names}")
        return col

    @staticmethod
    def _to_float(val, digits: int = 4) -> float | None:
        if val is None or pd.isna(val):
            return None
        return round(float(val), digits)

    def _recovery_score(
        self,
        price_chg: float,
        hist_delta: float | None,
        vol_ratio: float,
        adx_val: float | None,
        rising_rsi: bool,
        higher_low: bool,
    ) -> float:
        # Weight recovery momentum, MACD improvement, volume, and trend strength
        chg_component = min(max(price_chg / max(self.min_price_change_pct * 2.0, 0.6), 0.0), 1.0) * 0.30
        vol_component = min(max((vol_ratio - 1.0) / 1.0, 0.0), 1.0) * 0.25

        if hist_delta is not None and not pd.isna(hist_delta):
            hist_component = 0.25 if hist_delta > 0 else 0.0
        else:
            hist_component = 0.125 if not self.require_histogram_improving else 0.0

        if adx_val is not None and not pd.isna(adx_val):
            adx_component = min(max((adx_val - 10.0) / 25.0, 0.0), 1.0) * 0.15
        else:
            adx_component = 0.0

        bonus = (0.03 if rising_rsi else 0.0) + (0.02 if higher_low else 0.0)
        raw = 0.25 + chg_component + vol_component + hist_component + adx_component + bonus
        return round(min(max(raw, 0.05), 1.0), 4)

    def evaluate(self, indicators: pd.DataFrame) -> pd.DataFrame:
        output_columns = ["ts", "signal", "score", "details"]
        if indicators.empty:
            return pd.DataFrame(columns=output_columns)

        df = indicators.sort_values("ts").reset_index(drop=True).copy()

        ts = self._req_col(df, "ts", "timestamp")
        close = self._req_col(df, "close")
        volume = self._req_col(df, "volume")
        rsi = self._req_col(df, "rsi_14", "RSI", "rsi")

        low = self._opt_col(df, "low")
        macd_hist = self._opt_col(df, "macd_hist", "MACDh_12_26_9")
        price_chg_1 = self._opt_col(df, "price_change_1", "momentum_1h_pct")
        adx = self._opt_col(df, "adx_14", "ADX_14", "adx")
        ema_50 = self._opt_col(df, "ema_50", "EMA_50")

        if price_chg_1 is None:
            price_chg_1 = close.pct_change() * 100.0

        vol_sma = (
            volume.shift(1)
            .rolling(self.volume_period, min_periods=self.volume_period)
            .mean()
        )
        vol_ratio = np.where(
            vol_sma.notna() & (vol_sma > 0) & volume.notna(),
            volume / vol_sma,
            np.nan,
        )
        vol_ratio_s = pd.Series(vol_ratio, index=df.index)

        prev_rsi = rsi.shift(1)
        prev_hist = macd_hist.shift(1) if macd_hist is not None else pd.Series(np.nan, index=df.index)
        hist_delta = (macd_hist - prev_hist) if macd_hist is not None else pd.Series(np.nan, index=df.index)
        prev_low = low.shift(1) if low is not None else pd.Series(np.nan, index=df.index)

        in_oversold_zone = rsi.notna() & (rsi >= self.rsi_min) & (rsi <= self.rsi_max)
        cond_price = price_chg_1.notna() & (price_chg_1 >= self.min_price_change_pct)
        cond_hist = (
            True
            if (not self.require_histogram_improving or macd_hist is None)
            else (macd_hist.notna() & prev_hist.notna() & (macd_hist > prev_hist))
        )
        cond_vol = vol_ratio_s.notna() & (vol_ratio_s >= self.min_volume_ratio)
        cond_adx = (
            True
            if adx is None
            else (adx.notna() & (adx >= self.min_adx))
        )
        cond_ema50 = (
            True
            if (not self.require_above_ema50 or ema_50 is None)
            else (ema_50.notna() & close.notna() & (close > ema_50))
        )

        rising_rsi_s = rsi.notna() & prev_rsi.notna() & (rsi > prev_rsi)
        higher_low_s = (
            (low.notna() & prev_low.notna() & (low > prev_low))
            if low is not None
            else pd.Series(False, index=df.index)
        )

        cond_opt_rsi = True if not self.require_rising_rsi else rising_rsi_s
        cond_opt_low = True if not self.require_higher_low else higher_low_s

        recovery_ready = (
            in_oversold_zone
            & cond_price
            & cond_hist
            & cond_vol
            & cond_adx
            & cond_ema50
            & cond_opt_rsi
            & cond_opt_low
        )

        rows = []
        last_buy_idx: int | None = None

        for i in range(len(df)):
            if pd.isna(ts.iloc[i]):
                continue

            is_ready = bool(recovery_ready.iloc[i])
            in_cooldown = (
                last_buy_idx is not None
                and self.cooldown_bars > 0
                and (i - last_buy_idx) <= self.cooldown_bars
            )

            rsi_val = self._to_float(rsi.iloc[i], 2)
            prev_rsi_val = self._to_float(prev_rsi.iloc[i], 2)
            chg_val = self._to_float(price_chg_1.iloc[i], 3)
            hist_val = self._to_float(macd_hist.iloc[i] if macd_hist is not None else None, 5)
            prev_hist_val = self._to_float(prev_hist.iloc[i], 5)
            h_delta_val = self._to_float(hist_delta.iloc[i], 5)
            vol_val = self._to_float(vol_ratio_s.iloc[i], 3)
            adx_val = self._to_float(adx.iloc[i] if adx is not None else None, 2)
            ema50_val = self._to_float(ema_50.iloc[i] if ema_50 is not None else None, 6)

            details = {
                "rsi": rsi_val,
                "prev_rsi": prev_rsi_val,
                "rsi_improving": bool(rising_rsi_s.iloc[i]),
                "price_change_1": chg_val,
                "macd_hist": hist_val,
                "previous_macd_hist": prev_hist_val,
                "macd_hist_improving": bool(cond_hist if isinstance(cond_hist, bool) else cond_hist.iloc[i]),
                "macd_hist_delta": h_delta_val,
                "volume_ratio": vol_val,
                "adx": adx_val,
                "higher_low": bool(higher_low_s.iloc[i]),
                "ema_50": ema50_val,
                "above_ema_50": bool(cond_ema50 if isinstance(cond_ema50, bool) else cond_ema50.iloc[i]),
            }

            if is_ready and not in_cooldown:
                last_buy_idx = i
                score = self._recovery_score(
                    price_chg=float(price_chg_1.iloc[i] or 0.0),
                    hist_delta=h_delta_val,
                    vol_ratio=float(vol_ratio_s.iloc[i] or 0.0),
                    adx_val=adx_val,
                    rising_rsi=bool(rising_rsi_s.iloc[i]),
                    higher_low=bool(higher_low_s.iloc[i]),
                )
                rows.append({
                    "ts": int(ts.iloc[i]),
                    "signal": "OVERSOLD_RECOVERY_BUY",
                    "score": score,
                    "details": json.dumps(details),
                })
            elif self.emit_watch and bool(in_oversold_zone.iloc[i]):
                watch_score = round(min(max((40.0 - float(rsi.iloc[i])) / 60.0 + 0.10, 0.05), 0.45), 4)
                rows.append({
                    "ts": int(ts.iloc[i]),
                    "signal": "OVERSOLD_WATCH",
                    "score": watch_score,
                    "details": json.dumps(details),
                })

        return pd.DataFrame(rows, columns=output_columns)
