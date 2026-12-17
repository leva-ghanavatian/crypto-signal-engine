CREATE TABLE positions (
    id                   INT IDENTITY(1,1) PRIMARY KEY,
    exchange             VARCHAR(32)  NOT NULL,
    symbol               VARCHAR(32)  NOT NULL,
    entry_price          FLOAT        NOT NULL,
    quantity             FLOAT        NOT NULL,
    fee_rate             FLOAT        NOT NULL,
    tp_pct               FLOAT        NOT NULL,
    sl_pct               FLOAT        NOT NULL,
    trail_pct            FLOAT        NULL,
    tp_price             FLOAT        NOT NULL,
    sl_price             FLOAT        NOT NULL,
    break_even_price     FLOAT        NOT NULL,
    expected_net_profit  FLOAT        NOT NULL,
    expected_net_loss    FLOAT        NOT NULL,
    opened_at            BIGINT       NOT NULL,
    status               VARCHAR(16)  NOT NULL,
    highest_price        FLOAT        NULL,
    last_ts              BIGINT       NULL,
    tp_hit_ts            BIGINT       NULL,
    sl_hit_ts            BIGINT       NULL,
    trail_hit_ts         BIGINT       NULL,
    closed_at            BIGINT       NULL,
    close_price          FLOAT        NULL,
    close_reason         VARCHAR(32)  NULL,
    note                 NVARCHAR(200) NULL
);
CREATE INDEX IX_positions_status ON positions (status, exchange);

CREATE TABLE position_snapshots (
    position_id  BIGINT        NOT NULL,
    ts           BIGINT        NOT NULL,
    close_price  FLOAT         NOT NULL,
    net_pnl      FLOAT         NULL,
    net_pnl_pct  FLOAT         NULL,
    rsi_14       FLOAT         NULL,
    macd_hist    FLOAT         NULL,
    events       NVARCHAR(200) NULL,
    created_at   BIGINT        NOT NULL,
    CONSTRAINT PK_position_snapshots PRIMARY KEY (position_id, ts)
);

CREATE TABLE position_alerts (
    position_id  BIGINT       NOT NULL,   -- 0 = the periodic digest
    event        VARCHAR(32)  NOT NULL,
    ts           BIGINT       NOT NULL,   -- candle ts; 0 = once per position
    channel      VARCHAR(16)  NOT NULL,
    sent_at      BIGINT       NOT NULL,
    CONSTRAINT PK_position_alerts PRIMARY KEY (position_id, event, ts, channel)
);
