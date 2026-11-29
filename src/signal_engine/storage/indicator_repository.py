import pandas as pd
from sqlalchemy import Engine, func, insert, select

from signal_engine.storage.database import get_engine
from signal_engine.storage.tables import indicator_values as t
from signal_engine.domain.indicator_columns import INDICATOR_COLUMNS, RAW_COLUMNS

class IndicatorRepository:
    def __init__(self, engine: Engine | None = None) -> None:
        self._engine = engine or get_engine()

    def get_last_ts(self, exchange: str, symbol: str, timeframe: int) -> int | None:
        stmt = select(func.max(t.c.ts)).where(
            t.c.exchange == exchange, t.c.symbol == symbol, t.c.timeframe == timeframe
        )
        with self._engine.connect() as conn:
            return conn.execute(stmt).scalar()

    def insert_missing(self, exchange: str, symbol: str, timeframe: int, df: pd.DataFrame) -> int:
        """df: ts + raw columns + indicator columns. Skips timestamps already stored."""
        if df.empty:
            return 0
        with self._engine.begin() as conn:
            existing = set(conn.execute(
                select(t.c.ts).where(
                    t.c.exchange == exchange, t.c.symbol == symbol, t.c.timeframe == timeframe,
                    t.c.ts.between(int(df["ts"].min()), int(df["ts"].max())),
                )
            ).scalars())
            new = df[~df["ts"].isin(existing)]
            if new.empty:
                return 0
            records = new.astype(object).where(new.notna(), None).to_dict("records")   # NaN -> NULL
            for r in records:
                r.update(exchange=exchange, symbol=symbol, timeframe=timeframe)
            conn.execute(insert(t), records)
        return len(records)

        def load_window(self, exchange: str, symbol: str, timeframe: int, from_ts: int) -> pd.DataFrame:
            """Indicator rows with ts >= from_ts, oldest first; NULLs become NaN."""
            cols = ["ts", *RAW_COLUMNS, *INDICATOR_COLUMNS]
            stmt = select(*(t.c[name] for name in cols)).where(
            t.c.exchange == exchange, t.c.symbol == symbol,
            t.c.timeframe == timeframe, t.c.ts >= from_ts,
            ).order_by(t.c.ts)
            with self._engine.connect() as conn:
                df = pd.DataFrame(conn.execute(stmt).all(), columns=cols)
            return df.astype({"ts": "int64", **{c: "float64" for c in cols if c != "ts"}})