from sqlalchemy import Engine, insert, select, update

from signal_engine.storage.database import get_engine
from signal_engine.storage.tables import symbols as t


class SymbolRepository:
    def __init__(self, engine: Engine | None = None) -> None:
        self._engine = engine or get_engine()

    def get_active(self, exchange: str) -> list[str]:
        stmt = select(t.c.symbol).where(
            t.c.exchange == exchange, t.c.is_active.is_(True)
        ).order_by(t.c.symbol)
        with self._engine.connect() as conn:
            return list(conn.execute(stmt).scalars())

    def upsert(self, exchange: str, symbol: str, is_active: bool, note: str | None = None) -> None:
        with self._engine.begin() as conn:
            exists = conn.execute(
                select(t.c.symbol).where(t.c.exchange == exchange, t.c.symbol == symbol)
            ).first()
            if exists:
                conn.execute(update(t).where(t.c.exchange == exchange, t.c.symbol == symbol)
                             .values(is_active=is_active, note=note))
            else:
                conn.execute(insert(t).values(exchange=exchange, symbol=symbol,
                                              is_active=is_active, note=note))