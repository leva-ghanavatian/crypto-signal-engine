import pandas as pd

from signal_engine.domain.indicator_columns import RAW_COLUMNS
from dataclasses import asdict

from sqlalchemy import Engine, func, insert, select

from signal_engine.domain.models import Candle
from signal_engine.storage.database import get_engine
from signal_engine.storage.tables import raw_candles as t


class CandleRepository:
    def __init__(self, engine: Engine | None = None) -> None:
        self._engine = engine or get_engine()

    def get_last_ts(self, exchange: str, symbol: str, timeframe: int) -> int | None:
        stmt = select(func.max(t.c.ts)).where(
            t.c.exchange == exchange, t.c.symbol == symbol, t.c.timeframe == timeframe
        )
        with self._engine.connect() as conn:
            return conn.execute(stmt).scalar()

    def insert_missing(self, candles: list[Candle]) -> int:
        """Idempotent insert. All candles must share exchange, symbol and timeframe."""
        if not candles:
            return 0
        head = candles[0]
        lo, hi = min(c.ts for c in candles), max(c.ts for c in candles)
        with self._engine.begin() as conn:          # one transaction: all or nothing
            existing = set(conn.execute(
                select(t.c.ts).where(
                    t.c.exchange == head.exchange, t.c.symbol == head.symbol,
                    t.c.timeframe == head.timeframe, t.c.ts.between(lo, hi),
                )
            ).scalars())
            rows = [asdict(c) for c in candles if c.ts not in existing]
            if rows:
                conn.execute(insert(t), rows)
        return len(rows)

    def load_window(self, exchange: str, symbol: str, timeframe: int, from_ts: int) -> pd.DataFrame:
        """Candles with ts >= from_ts, oldest first, as a float DataFrame."""
        cols = ["ts", *RAW_COLUMNS]
        stmt = select(*(t.c[name] for name in cols)).where(
            t.c.exchange == exchange, t.c.symbol == symbol,
            t.c.timeframe == timeframe, t.c.ts >= from_ts,
        ).order_by(t.c.ts)
        with self._engine.connect() as conn:
            df = pd.DataFrame(conn.execute(stmt).all(), columns=cols)
        return df.astype({"ts": "int64", **{c: "float64" for c in RAW_COLUMNS}})