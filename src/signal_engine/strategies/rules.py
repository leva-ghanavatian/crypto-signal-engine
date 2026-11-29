"""Signed rules: every rule maps an indicator frame to a Series in [-1, +1].

    +1 = strongest bullish evidence, -1 = strongest bearish evidence, 0 = no opinion.
NaN means "cannot evaluate yet" (indicator still warming up); it is excluded from averages,
never treated as neutral. Rules are vectorised and only look at the current and PREVIOUS rows.
"""
import numpy as np
import pandas as pd


def rsi_level(df: pd.DataFrame, neutral_band: float = 10.0, full_at: float = 20.0) -> pd.Series:
    """Contrarian RSI. 40-60 -> 0, 30 -> +1 (oversold), 70 -> -1 (overbought), linear in between."""
    dist = df["rsi_14"] - 50.0
    magnitude = ((dist.abs() - neutral_band) / (full_at - neutral_band)).clip(0.0, 1.0)
    return (-np.sign(dist) * magnitude) + 0.0


def rsi_ema_cross(df: pd.DataFrame, cross: float = 0.8, aligned_base: float = 0.2,
                  aligned_gain: float = 0.4, aligned_max: float = 0.6) -> pd.Series:
    """RSI crossing its EMA (momentum turning) is stronger evidence than merely sitting above/below."""
    rsi, ema = df["rsi_14"], df["rsi_ema_10"]
    prev_rsi, prev_ema = rsi.shift(1), ema.shift(1)
    up = (prev_rsi <= prev_ema) & (rsi > ema)
    down = (prev_rsi >= prev_ema) & (rsi < ema)
    gap = ((rsi - ema).abs() / ema.abs().replace(0, np.nan)).fillna(0.0)
    aligned = (aligned_base + aligned_gain * gap).clip(upper=aligned_max)
    score = np.select([up, down, rsi > ema, rsi < ema], [cross, -cross, aligned, -aligned], default=0.0)
    return pd.Series(score, index=df.index).where(rsi.notna() & ema.notna())


def macd(df: pd.DataFrame, cross: float = 0.7, aligned_base: float = 0.3,
         aligned_gain: float = 0.7) -> pd.Series:
    """MACD line vs signal line: fresh crossovers and the size of the histogram relative to MACD."""
    line, signal, hist = df["macd"], df["macd_signal"], df["macd_hist"]
    prev_line, prev_signal = line.shift(1), signal.shift(1)
    up = (prev_line <= prev_signal) & (line > signal)
    down = (prev_line >= prev_signal) & (line < signal)
    ratio = (hist.abs() / line.abs().replace(0, np.nan)).fillna(0.0)
    aligned = (aligned_base + aligned_gain * ratio).clip(upper=1.0)
    score = np.select([up, down, line > signal, line < signal], [cross, -cross, aligned, -aligned], default=0.0)
    return pd.Series(score, index=df.index).where(line.notna() & signal.notna())


def bollinger(df: pd.DataFrame, touch_base: float = 0.6, touch_gain: float = 20.0,
              zone_edge: float = 0.3) -> pd.Series:
    """Mean-reversion at the bands: below the lower band is bullish, above the upper is bearish."""
    close, lower, upper = df["close"], df["bb_lower"], df["bb_upper"]
    width = upper - lower
    pct_b = ((close - lower) / width).where(width > 0, 0.5)
    below, above = close <= lower, close >= upper
    below_depth = ((lower - close) / lower.abs().replace(0, np.nan)).fillna(0.0)
    above_depth = ((close - upper) / close.abs().replace(0, np.nan)).fillna(0.0)
    touch_buy = (touch_base + touch_gain * below_depth).clip(upper=1.0)
    touch_sell = (touch_base + touch_gain * above_depth).clip(upper=1.0)
    lower_zone = 0.2 + 0.4 * (zone_edge - pct_b) / zone_edge
    upper_zone = 0.2 + 0.4 * (pct_b - (1.0 - zone_edge)) / zone_edge
    score = np.select([below, above, pct_b < zone_edge, pct_b > 1.0 - zone_edge],
                      [touch_buy, -touch_sell, lower_zone, -upper_zone], default=0.0)
    return pd.Series(score, index=df.index).where(lower.notna() & upper.notna())


def momentum(df: pd.DataFrame, full_at_pct: float = 2.5, accel_threshold: float = 0.5,
             accel_bonus: float = 0.1, roc_threshold: float = 2.0, roc_bonus: float = 0.1) -> pd.Series:
    """Last-candle % change, nudged by acceleration and 10-candle ROC (both now actually populated)."""
    base = (df["price_change_1"] / full_at_pct).clip(-1.0, 1.0)
    accel = df["momentum_acceleration"]
    roc = df["roc_10"]
    accel_adj = np.select([accel > accel_threshold, accel < -accel_threshold], [accel_bonus, -accel_bonus], 0.0)
    roc_adj = np.select([roc > roc_threshold, roc < -roc_threshold], [roc_bonus, -roc_bonus], 0.0)
    return (base + accel_adj + roc_adj).clip(-1.0, 1.0).where(df["price_change_1"].notna())


def trend(df: pd.DataFrame, adx_floor: float = 15.0, adx_full: float = 50.0) -> pd.Series:
    """ADX says HOW strong the trend is, +DI/-DI say WHICH WAY. Strength is signed by direction."""
    magnitude = ((df["adx_14"] - adx_floor) / (adx_full - adx_floor)).clip(0.0, 1.0)
    direction = np.sign(df["dmp_14"] - df["dmn_14"])
    valid = df["adx_14"].notna() & df["dmp_14"].notna() & df["dmn_14"].notna()
    return ((direction * magnitude) + 0.0).where(valid)


def price_action(df: pd.DataFrame) -> pd.Series:
    """Candlestick patterns, now symmetric (the old code only knew bullish ones)."""
    o, h, l, c = df["open"], df["high"], df["low"], df["close"]
    po, ph, pl, pc = (df[k].shift(1) for k in ("open", "high", "low", "close"))
    body = (c - o).abs()
    upper_wick = h - np.maximum(c, o)
    lower_wick = np.minimum(c, o) - l
    prev_bear, prev_bull = pc < po, pc > po
    mid = (po + pc) / 2.0

    bull_engulf = prev_bear & (c > o) & (o <= pc) & (c >= po)
    bear_engulf = prev_bull & (c < o) & (o >= pc) & (c <= po)
    hammer = (body > 0) & (c > o) & (lower_wick > 2 * body) & (upper_wick < 0.5 * body)
    shooting_star = (body > 0) & (c < o) & (upper_wick > 2 * body) & (lower_wick < 0.5 * body)
    piercing = prev_bear & (o < pc) & (c > mid) & (c < po)
    dark_cloud = prev_bull & (o > pc) & (c < mid) & (c > po)
    higher_high, higher_low, lower_high, lower_low = h > ph, l > pl, h < ph, l < pl

    conditions = [bull_engulf, bear_engulf, hammer, shooting_star, piercing, dark_cloud,
                  higher_high & higher_low, lower_high & lower_low,
                  higher_high, lower_low, higher_low, lower_high]
    values = [0.8, -0.8, 0.6, -0.6, 0.5, -0.5, 0.4, -0.4, 0.2, -0.2, 0.1, -0.1]
    return pd.Series(np.select(conditions, values, default=0.0), index=df.index).where(pc.notna())


RULES = {
    "rsi": rsi_level,
    "rsi_ema": rsi_ema_cross,
    "macd": macd,
    "bollinger": bollinger,
    "momentum": momentum,
    "trend": trend,
    "price_action": price_action,
}