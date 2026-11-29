IF OBJECT_ID('dbo.raw_candles', 'U') IS NULL
CREATE TABLE dbo.raw_candles (
    exchange    VARCHAR(32)    NOT NULL,
    symbol      VARCHAR(32)    NOT NULL,
    timeframe   SMALLINT       NOT NULL,        -- minutes (60 = 1h)
    ts          BIGINT         NOT NULL,        -- candle open time, UTC epoch seconds
    ts_utc      AS DATEADD(SECOND, CAST(ts AS INT), CAST('19700101' AS DATETIME2(0))),
    [open]      DECIMAL(28,10) NOT NULL,
    [high]      DECIMAL(28,10) NOT NULL,
    [low]       DECIMAL(28,10) NOT NULL,
    [close]     DECIMAL(28,10) NOT NULL,
    volume      DECIMAL(28,10) NOT NULL,
    inserted_at DATETIME2(0)   NOT NULL CONSTRAINT DF_raw_inserted DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_raw_candles PRIMARY KEY (exchange, symbol, timeframe, ts),
    CONSTRAINT CK_raw_candles_hl CHECK ([high] >= [low])
);