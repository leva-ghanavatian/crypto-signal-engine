from sqlalchemy import (BigInteger, Boolean, Column, Float, Integer, MetaData, SmallInteger,
                        String, Table, Unicode, UnicodeText)

from signal_engine.domain.indicator_columns import INDICATOR_COLUMNS, RAW_COLUMNS

metadata = MetaData()

symbols = Table(
    "symbols", metadata,
    Column("exchange", String(32), primary_key=True),
    Column("symbol", String(32), primary_key=True),
    Column("is_active", Boolean, nullable=False),
    Column("note", Unicode(200)),
)

raw_candles = Table(
    "raw_candles", metadata,
    Column("exchange", String(32), primary_key=True),
    Column("symbol", String(32), primary_key=True),
    Column("timeframe", SmallInteger, primary_key=True),
    Column("ts", BigInteger, primary_key=True),
    Column("open", Float, nullable=False),
    Column("high", Float, nullable=False),
    Column("low", Float, nullable=False),
    Column("close", Float, nullable=False),
    Column("volume", Float, nullable=False),
)

indicator_values = Table(
    "indicator_values", metadata,
    Column("exchange", String(32), primary_key=True),
    Column("symbol", String(32), primary_key=True),
    Column("timeframe", SmallInteger, primary_key=True),
    Column("ts", BigInteger, primary_key=True),
    *[Column(name, Float, nullable=False) for name in RAW_COLUMNS],
    *[Column(name, Float) for name in INDICATOR_COLUMNS],
)

signals = Table(
    "signals", metadata,
    Column("exchange", String(32), primary_key=True),
    Column("symbol", String(32), primary_key=True),
    Column("timeframe", SmallInteger, primary_key=True),
    Column("ts", BigInteger, primary_key=True),
    Column("strategy", String(64), primary_key=True),
    Column("strategy_version", String(16), primary_key=True),
    Column("signal", String(64), nullable=False),
    Column("score", Float, nullable=False),
    Column("details", UnicodeText),
)

notifications_sent = Table(
    "notifications_sent", metadata,
    Column("exchange", String(32), primary_key=True),
    Column("symbol", String(32), primary_key=True),
    Column("timeframe", SmallInteger, primary_key=True),
    Column("ts", BigInteger, primary_key=True),
    Column("strategy", String(64), primary_key=True),
    Column("strategy_version", String(16), primary_key=True),
    Column("channel", String(16), primary_key=True),
    Column("sent_at", BigInteger, nullable=False),
)

positions = Table(
    "positions", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("exchange", String(32), nullable=False),
    Column("symbol", String(32), nullable=False),
    Column("entry_price", Float, nullable=False),
    Column("quantity", Float, nullable=False),
    Column("fee_rate", Float, nullable=False),
    Column("tp_pct", Float, nullable=False),
    Column("sl_pct", Float, nullable=False),
    Column("trail_pct", Float),
    Column("tp_price", Float, nullable=False),
    Column("sl_price", Float, nullable=False),
    Column("break_even_price", Float, nullable=False),
    Column("expected_net_profit", Float, nullable=False),
    Column("expected_net_loss", Float, nullable=False),
    Column("opened_at", BigInteger, nullable=False),
    Column("status", String(16), nullable=False),
    Column("highest_price", Float),
    Column("last_ts", BigInteger),
    Column("tp_hit_ts", BigInteger),
    Column("sl_hit_ts", BigInteger),
    Column("trail_hit_ts", BigInteger),
    Column("closed_at", BigInteger),
    Column("close_price", Float),
    Column("close_reason", String(32)),
    Column("note", Unicode(200)),
)

position_snapshots = Table(
    "position_snapshots", metadata,
    Column("position_id", BigInteger, primary_key=True),
    Column("ts", BigInteger, primary_key=True),
    Column("close_price", Float, nullable=False),
    Column("net_pnl", Float),
    Column("net_pnl_pct", Float),
    Column("rsi_14", Float),
    Column("macd_hist", Float),
    Column("events", Unicode(200)),
    Column("created_at", BigInteger, nullable=False),
)

position_alerts = Table(
    "position_alerts", metadata,
    Column("position_id", BigInteger, primary_key=True),   # 0 = the periodic digest
    Column("event", String(32), primary_key=True),
    Column("ts", BigInteger, primary_key=True),            # candle ts; 0 = once per position
    Column("channel", String(16), primary_key=True),
    Column("sent_at", BigInteger, nullable=False),
)