IF OBJECT_ID('dbo.signals', 'U') IS NULL
CREATE TABLE dbo.signals (
    exchange         VARCHAR(32)   NOT NULL,
    symbol           VARCHAR(32)   NOT NULL,
    timeframe        SMALLINT      NOT NULL,
    ts               BIGINT        NOT NULL,
    strategy         VARCHAR(64)   NOT NULL,    -- e.g. 'oversold_reversal'
    strategy_version VARCHAR(16)   NOT NULL,
    signal           VARCHAR(16)   NOT NULL,    -- BUY / SELL / NEUTRAL
    score            FLOAT         NOT NULL,    -- signed: -1 (strong sell) .. +1 (strong buy)
    details          NVARCHAR(MAX) NULL,        -- JSON: which conditions fired
    created_at       DATETIME2(0)  NOT NULL CONSTRAINT DF_signals_created DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_signals PRIMARY KEY (exchange, symbol, timeframe, ts, strategy, strategy_version),
    CONSTRAINT CK_signals_score CHECK (score BETWEEN -1 AND 1)
);