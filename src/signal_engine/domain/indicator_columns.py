"""Single source of truth for the indicator_values schema (mirrors sql/schema/003)."""

KEY_COLUMNS = ["exchange", "symbol", "timeframe", "ts"]
RAW_COLUMNS = ["open", "high", "low", "close", "volume"]

INDICATOR_COLUMNS = [
    # momentum / oscillators
    "rsi_14", "rsi_ema_10", "stoch_k", "stoch_d", "stochrsi_k", "stochrsi_d",
    "mfi_14", "cci_20", "willr_14", "ao", "uo", "tsi", "tsi_signal",
    "rvgi", "rvgi_signal", "bop", "mom_10", "roc_2", "roc_5", "roc_10",
    # trend
    "macd", "macd_signal", "macd_hist", "adx_14", "dmp_14", "dmn_14", "chop_14",
    "psar_long", "psar_short", "psar_reversal",
    "ichi_tenkan", "ichi_kijun", "ichi_span_a", "ichi_span_b",
    # moving averages
    "ema_10", "ema_20", "ema_50", "sma_10", "sma_50", "hma_16", "vwma_20",
    # volatility / bands
    "bb_lower", "bb_middle", "bb_upper", "bb_bandwidth", "bb_percent_b",
    "kc_lower", "kc_basis", "kc_upper", "atr_14",
    # volume
    "obv", "ad", "cmf_20", "vpt", "vwap",
    # price change (percent)
    "price_change_1", "price_change_2", "price_change_3", "momentum_acceleration",
]