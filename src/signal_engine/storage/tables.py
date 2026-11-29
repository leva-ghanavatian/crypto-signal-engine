from sqlalchemy import (BigInteger, Boolean, Column, Float, MetaData, SmallInteger,
                        String, Table, Unicode)
from signal_engine.domain.indicator_columns import INDICATOR_COLUMNS, RAW_COLUMNS
from sqlalchemy import (BigInteger, Boolean, Column, Float, MetaData, SmallInteger,
                        String, Table, Unicode, UnicodeText)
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
    Column("signal", String(16), nullable=False),
    Column("score", Float, nullable=False),
    Column("details", UnicodeText),
)