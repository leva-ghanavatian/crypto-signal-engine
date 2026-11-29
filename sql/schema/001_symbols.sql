IF OBJECT_ID('dbo.symbols', 'U') IS NULL
CREATE TABLE dbo.symbols (
    exchange    VARCHAR(32)  NOT NULL,
    symbol      VARCHAR(32)  NOT NULL,          -- e.g. BTCIRT, 1K_SHIBIRT
    is_active   BIT          NOT NULL CONSTRAINT DF_symbols_active DEFAULT 1,
    note        NVARCHAR(200) NULL,             -- e.g. 'caution', reason for deactivation
    created_at  DATETIME2(0) NOT NULL CONSTRAINT DF_symbols_created DEFAULT SYSUTCDATETIME(),
    CONSTRAINT PK_symbols PRIMARY KEY (exchange, symbol)
);