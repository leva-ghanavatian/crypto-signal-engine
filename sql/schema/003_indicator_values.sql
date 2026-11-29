IF OBJECT_ID('dbo.indicator_values', 'U') IS NULL
CREATE TABLE dbo.indicator_values (
    -- key
    exchange    VARCHAR(32)    NOT NULL,
    symbol      VARCHAR(32)    NOT NULL,
    timeframe   SMALLINT       NOT NULL,
    ts          BIGINT         NOT NULL,
    ts_utc      AS DATEADD(SECOND, CAST(ts AS INT), CAST('19700101' AS DATETIME2(0))),

    -- raw (copied from raw_candles so queries need no join)
    [open]      DECIMAL(28,10) NOT NULL,
    [high]      DECIMAL(28,10) NOT NULL,
    [low]       DECIMAL(28,10) NOT NULL,
    [close]     DECIMAL(28,10) NOT NULL,
    volume      DECIMAL(28,10) NOT NULL,

    -- momentum / oscillators
    rsi_14          FLOAT NULL,
    rsi_ema_10      FLOAT NULL,
    stoch_k         FLOAT NULL,   -- 14,3,3
    stoch_d         FLOAT NULL,
    stochrsi_k      FLOAT NULL,   -- 14,14,3,3
    stochrsi_d      FLOAT NULL,
    mfi_14          FLOAT NULL,
    cci_20          FLOAT NULL,
    willr_14        FLOAT NULL,
    ao              FLOAT NULL,   -- 5,34
    uo              FLOAT NULL,   -- 7,14,28
    tsi             FLOAT NULL,   -- 13,25
    tsi_signal      FLOAT NULL,
    rvgi            FLOAT NULL,   -- 14
    rvgi_signal     FLOAT NULL,
    bop             FLOAT NULL,
    mom_10          FLOAT NULL,
    roc_2           FLOAT NULL,
    roc_5           FLOAT NULL,
    roc_10          FLOAT NULL,

    -- trend
    macd            FLOAT NULL,   -- 12,26,9
    macd_signal     FLOAT NULL,
    macd_hist       FLOAT NULL,
    adx_14          FLOAT NULL,
    dmp_14          FLOAT NULL,
    dmn_14          FLOAT NULL,
    chop_14         FLOAT NULL,
    psar_long       FLOAT NULL,
    psar_short      FLOAT NULL,
    psar_reversal   FLOAT NULL,
    ichi_tenkan     FLOAT NULL,   -- 9
    ichi_kijun      FLOAT NULL,   -- 26
    ichi_span_a     FLOAT NULL,
    ichi_span_b     FLOAT NULL,   -- 52 (chikou span omitted: it looks into the future)

    -- moving averages
    ema_10          FLOAT NULL,
    ema_20          FLOAT NULL,
    ema_50          FLOAT NULL,
    sma_10          FLOAT NULL,
    sma_50          FLOAT NULL,
    hma_16          FLOAT NULL,
    vwma_20         FLOAT NULL,

    -- volatility / bands
    bb_lower        FLOAT NULL,   -- 20, 2 std
    bb_middle       FLOAT NULL,
    bb_upper        FLOAT NULL,
    bb_bandwidth    FLOAT NULL,
    bb_percent_b    FLOAT NULL,
    kc_lower        FLOAT NULL,
    kc_basis        FLOAT NULL,
    kc_upper        FLOAT NULL,
    atr_14          FLOAT NULL,

    -- volume
    obv             FLOAT NULL,
    ad              FLOAT NULL,
    cmf_20          FLOAT NULL,
    vpt             FLOAT NULL,
    vwap            FLOAT NULL,   -- daily-reset, defined in the indicator step

    -- price change (percent)
    price_change_1        FLOAT NULL,
    price_change_2        FLOAT NULL,
    price_change_3        FLOAT NULL,
    momentum_acceleration FLOAT NULL,

    computed_at DATETIME2(0) NOT NULL CONSTRAINT DF_ind_computed DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_indicator_values PRIMARY KEY (exchange, symbol, timeframe, ts)
);