from sqlalchemy import Engine, insert, select, update

from signal_engine.storage.database import get_engine
from signal_engine.storage.tables import position_alerts as a
from signal_engine.storage.tables import position_snapshots as sn
from signal_engine.storage.tables import positions as t


class PositionRepository:
    def __init__(self, engine: Engine | None = None) -> None:
        self._engine = engine or get_engine()

    def add(self, **values) -> int:
        """Insert an OPEN position and return its id."""
        with self._engine.begin() as conn:
            result = conn.execute(insert(t).values(status="OPEN", **values))
            return int(result.inserted_primary_key[0])

    def get(self, position_id: int) -> dict | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(t).where(t.c.id == position_id)).first()
        return dict(row._mapping) if row else None

    def list_positions(self, exchange: str | None = None, only_open: bool = True) -> list[dict]:
        stmt = select(t).order_by(t.c.id)
        if exchange:
            stmt = stmt.where(t.c.exchange == exchange)
        if only_open:
            stmt = stmt.where(t.c.status == "OPEN")
        with self._engine.connect() as conn:
            return [dict(row._mapping) for row in conn.execute(stmt)]

    def update_state(self, position_id: int, **values) -> None:
        with self._engine.begin() as conn:
            conn.execute(update(t).where(t.c.id == position_id).values(**values))

    def close(self, position_id: int, close_price: float, closed_at: int, reason: str) -> None:
        self.update_state(position_id, status="CLOSED", close_price=close_price,
                          closed_at=closed_at, close_reason=reason)

    def last_snapshot(self, position_id: int) -> dict | None:
        stmt = select(sn).where(sn.c.position_id == position_id).order_by(sn.c.ts.desc()).limit(1)
        with self._engine.connect() as conn:
            row = conn.execute(stmt).first()
        return dict(row._mapping) if row else None

    def save_snapshot(self, row: dict) -> None:
        """Idempotent: one snapshot per (position, candle)."""
        with self._engine.begin() as conn:
            exists = conn.execute(select(sn.c.ts).where(
                sn.c.position_id == row["position_id"], sn.c.ts == row["ts"])).first()
            if not exists:
                conn.execute(insert(sn), [row])

    def sent_keys(self, position_ids: list[int], channel: str) -> set[tuple[int, str, int]]:
        """(position_id, event, ts) already delivered on this channel."""
        stmt = select(a.c.position_id, a.c.event, a.c.ts).where(
            a.c.position_id.in_(position_ids), a.c.channel == channel)
        with self._engine.connect() as conn:
            return {(r[0], r[1], r[2]) for r in conn.execute(stmt)}

    def mark_sent(self, keys: list[tuple[int, str, int]], channel: str, sent_at: int) -> None:
        if not keys:
            return
        with self._engine.begin() as conn:
            done = {(r[0], r[1], r[2]) for r in conn.execute(select(a.c.position_id, a.c.event, a.c.ts).where(
                a.c.position_id.in_({k[0] for k in keys}), a.c.channel == channel))}
            rows = [{"position_id": p, "event": e, "ts": ts, "channel": channel, "sent_at": sent_at}
                    for p, e, ts in dict.fromkeys(keys) if (p, e, ts) not in done]
            if rows:
                conn.execute(insert(a), rows)
