import pandas as pd
from sqlalchemy import Engine, func, insert, select

from signal_engine.storage.database import get_engine
from signal_engine.storage.tables import signals as t


class SignalRepository:
    def __init__(self, engine: Engine | None = None) -> None:
        self._engine = engine or get_engine()

    def get_last_ts(self, exchange: str, symbol: str, timeframe: int,
                    strategy: str, version: str) -> int | None:
        stmt = select(func.max(t.c.ts)).where(
            t.c.exchange == exchange, t.c.symbol == symbol, t.c.timeframe == timeframe,
            t.c.strategy == strategy, t.c.strategy_version == version)
        with self._engine.connect() as conn:
            return conn.execute(stmt).scalar()

    def insert_missing(self, exchange: str, symbol: str, timeframe: int,
                       strategy: str, version: str, df: pd.DataFrame) -> int:
        """df: ts, signal, score, details. Skips timestamps already stored for this strategy version."""
        if df.empty:
            return 0
        with self._engine.begin() as conn:
            existing = set(conn.execute(
                select(t.c.ts).where(
                    t.c.exchange == exchange, t.c.symbol == symbol, t.c.timeframe == timeframe,
                    t.c.strategy == strategy, t.c.strategy_version == version,
                    t.c.ts.between(int(df["ts"].min()), int(df["ts"].max())))
            ).scalars())
            new = df[~df["ts"].isin(existing)]
            if new.empty:
                return 0
            records = new[["ts", "signal", "score", "details"]].astype(object).to_dict("records")
            for r in records:
                r.update(exchange=exchange, symbol=symbol, timeframe=timeframe,
                         strategy=strategy, strategy_version=version)
            conn.execute(insert(t), records)
        return len(records)
    
    def load(self, exchange: str, symbol: str, timeframe: int, strategy: str, version: str) -> pd.DataFrame:
        """All stored signals of one strategy version for a symbol, oldest first."""
        stmt = select(t.c.ts, t.c.signal, t.c.score).where(
            t.c.exchange == exchange, t.c.symbol == symbol, t.c.timeframe == timeframe,
            t.c.strategy == strategy, t.c.strategy_version == version).order_by(t.c.ts)
        with self._engine.connect() as conn:
            df = pd.DataFrame(conn.execute(stmt).all(), columns=["ts", "signal", "score"])
        return df.astype({"ts": "int64", "score": "float64"})
    
    def find_since(self, exchange: str, symbol: str, timeframe: int, since_ts: int,
                   labels: tuple[str, ...]) -> list[dict]:
        """Stored signals with ts >= since_ts whose label is in `labels`, oldest first."""
        if not labels:
            return []
        stmt = select(t.c.ts, t.c.strategy, t.c.strategy_version, t.c.signal, t.c.score).where(
            t.c.exchange == exchange, t.c.symbol == symbol, t.c.timeframe == timeframe,
            t.c.ts >= since_ts, t.c.signal.in_(labels)).order_by(t.c.ts, t.c.strategy)
        with self._engine.connect() as conn:
            return [dict(row._mapping) for row in conn.execute(stmt)]