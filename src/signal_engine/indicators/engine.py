import numpy as np
import pandas as pd
import pandas_ta as ta

from signal_engine.domain.indicator_columns import INDICATOR_COLUMNS


def _pick(result, prefix: str) -> pd.Series:
    """Select one output column by name prefix.

    pandas_ta names columns differently across versions (BBU_20_2.0 vs BBU_20_2.0_2.0),
    so we match the stable prefix and fail loudly if it is missing or ambiguous.
    """
    if isinstance(result, tuple):              # e.g. ichimoku returns (main, forward_span)
        result = result[0]
    if result is None:                         # pandas_ta returns None when there is too little history
        return None
    if isinstance(result, pd.Series):
        return result
    if isinstance(result, tuple):              # e.g. ichimoku returns (main, forward_span)
        result = result[0]
    if isinstance(result, pd.Series):
        return result
    matches = [c for c in result.columns if c.startswith(prefix)]
    if len(matches) != 1:
        raise ValueError(f"expected exactly one column starting with {prefix!r}, got {matches}")
    return result[matches[0]]


def compute_indicators(candles: pd.DataFrame) -> pd.DataFrame:
    """Compute all indicators for ONE symbol/timeframe.

    candles: columns ts, open, high, low, close, volume; ascending ts, no duplicates.
    Returns a frame with the same row order and exactly INDICATOR_COLUMNS.
    Every value at row t uses only rows <= t (no look-ahead).
    """
    d = candles.reset_index(drop=True)
    o, h, l, c, v = (d[k].astype(float) for k in ("open", "high", "low", "close", "volume"))
    out = pd.DataFrame(index=d.index)

    # --- momentum / oscillators
    out["rsi_14"] = ta.rsi(c, length=14)
    out["rsi_ema_10"] = ta.ema(out["rsi_14"], length=10)
    stoch = ta.stoch(h, l, c, k=14, d=3, smooth_k=3)
    out["stoch_k"], out["stoch_d"] = _pick(stoch, "STOCHk_"), _pick(stoch, "STOCHd_")
    srsi = ta.stochrsi(c, length=14, rsi_length=14, k=3, d=3)
    out["stochrsi_k"], out["stochrsi_d"] = _pick(srsi, "STOCHRSIk_"), _pick(srsi, "STOCHRSId_")
    out["mfi_14"] = ta.mfi(h, l, c, v, length=14)
    out["cci_20"] = ta.cci(h, l, c, length=20)
    out["willr_14"] = ta.willr(h, l, c, length=14)
    out["ao"] = ta.ao(h, l)
    out["uo"] = ta.uo(h, l, c, fast=7, medium=14, slow=28)
    tsi = ta.tsi(c, fast=13, slow=25)
    out["tsi"], out["tsi_signal"] = _pick(tsi, "TSI_"), _pick(tsi, "TSIs_")
    rvgi = ta.rvgi(o, h, l, c, length=14)
    out["rvgi"], out["rvgi_signal"] = _pick(rvgi, "RVGI_"), _pick(rvgi, "RVGIs_")
    out["bop"] = ta.bop(o, h, l, c)
    out["mom_10"] = ta.mom(c, length=10)
    out["roc_2"], out["roc_5"], out["roc_10"] = (ta.roc(c, length=n) for n in (2, 5, 10))

    # --- trend
    macd = ta.macd(c, fast=12, slow=26, signal=9)
    out["macd"], out["macd_hist"], out["macd_signal"] = (
        _pick(macd, "MACD_"), _pick(macd, "MACDh_"), _pick(macd, "MACDs_"))
    adx = ta.adx(h, l, c, length=14)
    out["adx_14"], out["dmp_14"], out["dmn_14"] = (
        _pick(adx, "ADX_"), _pick(adx, "DMP_"), _pick(adx, "DMN_"))
    out["chop_14"] = ta.chop(h, l, c, length=14)
    psar = ta.psar(h, l, c, af0=0.02, af=0.02, max_af=0.2)
    out["psar_long"], out["psar_short"], out["psar_reversal"] = (
        _pick(psar, "PSARl_"), _pick(psar, "PSARs_"), _pick(psar, "PSARr_"))
    # include_chikou=False: the chikou span is close shifted into the PAST, i.e. it leaks the future
    ichi = ta.ichimoku(h, l, c, tenkan=9, kijun=26, senkou=52, include_chikou=False)
    out["ichi_tenkan"], out["ichi_kijun"] = _pick(ichi, "ITS_"), _pick(ichi, "IKS_")
    out["ichi_span_a"], out["ichi_span_b"] = _pick(ichi, "ISA_"), _pick(ichi, "ISB_")

    # --- moving averages
    out["ema_10"], out["ema_20"], out["ema_50"] = (ta.ema(c, length=n) for n in (10, 20, 50))
    out["sma_10"], out["sma_50"] = (ta.sma(c, length=n) for n in (10, 50))
    out["hma_16"] = ta.hma(c, length=16)
    out["vwma_20"] = ta.vwma(c, v, length=20)

    # --- volatility / bands
    bb = ta.bbands(c, length=20, std=2)
    out["bb_lower"], out["bb_middle"], out["bb_upper"] = (
        _pick(bb, "BBL_"), _pick(bb, "BBM_"), _pick(bb, "BBU_"))
    out["bb_bandwidth"], out["bb_percent_b"] = _pick(bb, "BBB_"), _pick(bb, "BBP_")
    kc = ta.kc(h, l, c)
    out["kc_lower"], out["kc_basis"], out["kc_upper"] = (
        _pick(kc, "KCLe_"), _pick(kc, "KCBe_"), _pick(kc, "KCUe_"))
    out["atr_14"] = ta.atr(h, l, c, length=14)

    # --- volume
    out["obv"] = ta.obv(c, v)
    out["ad"] = ta.ad(h, l, c, v)
    out["cmf_20"] = ta.cmf(h, l, c, v, length=20)
    out["vpt"] = ta.pvt(c, v)
    day = pd.to_datetime(d["ts"], unit="s", utc=True).dt.tz_convert(tz).dt.floor("D")   # VWAP resets each local day
    typical_x_vol = (h + l + c) / 3 * v
    out["vwap"] = typical_x_vol.groupby(day).cumsum() / v.groupby(day).cumsum()

    # --- price change (percent) and its acceleration
    out["price_change_1"], out["price_change_2"], out["price_change_3"] = (
        c.pct_change(n) * 100 for n in (1, 2, 3))
    out["momentum_acceleration"] = out["price_change_1"].diff()

    return out[INDICATOR_COLUMNS].replace([np.inf, -np.inf], np.nan)