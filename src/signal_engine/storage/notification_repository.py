from sqlalchemy import Engine, and_, func, insert, select
from signal_engine.domain.alert_rules import AlertRule, Condition
from signal_engine.storage.tables import indicator_values as iv
from signal_engine.storage.database import get_engine
from signal_engine.storage.tables import notifications_sent as n
from signal_engine.storage.tables import raw_candles as c
from signal_engine.storage.tables import signals as s


class NotificationRepository:
    def __init__(self, engine: Engine | None = None) -> None:
        self._engine = engine or get_engine()

    def find_pending(self, exchange: str, timeframe: int, rule: AlertRule, since_ts: int,
                     channel: str) -> list[dict]:
        """Signals matching `rule` that were not yet sent on this channel, with the candle close price."""
        sent_join = and_(n.c.exchange == s.c.exchange, n.c.symbol == s.c.symbol,
                         n.c.timeframe == s.c.timeframe, n.c.ts == s.c.ts,
                         n.c.strategy == s.c.strategy, n.c.strategy_version == s.c.strategy_version,
                         n.c.channel == channel)
        candle_join = and_(c.c.exchange == s.c.exchange, c.c.symbol == s.c.symbol,
                           c.c.timeframe == s.c.timeframe, c.c.ts == s.c.ts)
        indicator_join = and_(iv.c.exchange == s.c.exchange, iv.c.symbol == s.c.symbol,
                              iv.c.timeframe == s.c.timeframe, iv.c.ts == s.c.ts)
        score = func.abs(s.c.score) if rule.abs_score else s.c.score
        stmt = (
            select(s.c.exchange, s.c.symbol, s.c.timeframe, s.c.ts, s.c.strategy,
                   s.c.strategy_version, s.c.signal, s.c.score, s.c.details, c.c.close)
            .select_from(s.outerjoin(n, sent_join).outerjoin(c, candle_join).outerjoin(iv, indicator_join))
            .where(s.c.exchange == exchange, s.c.timeframe == timeframe,
                   s.c.ts >= since_ts, n.c.ts.is_(None))
            .order_by(s.c.ts, s.c.symbol, s.c.strategy))

        if "fresh_hist_cross" in rule.flags:       # needs the previous candle
            prev = iv.alias("prev_iv")
            stmt = stmt.join(prev, and_(prev.c.exchange == s.c.exchange, prev.c.symbol == s.c.symbol,
                                        prev.c.timeframe == s.c.timeframe,
                                        prev.c.ts == s.c.ts - timeframe * 60))
            stmt = stmt.where(prev.c.macd_hist <= 0, iv.c.macd_hist > 0)

        if rule.strategies:
            stmt = stmt.where(s.c.strategy.in_(rule.strategies))
        if rule.exclude_strategies:
            stmt = stmt.where(s.c.strategy.not_in(rule.exclude_strategies))
        if rule.version is not None:
            stmt = stmt.where(s.c.strategy_version == rule.version)
        if rule.signals:
            stmt = stmt.where(s.c.signal.in_(rule.signals))
        if rule.min_score is not None:
            stmt = stmt.where(score >= rule.min_score)
        for column, cond in rule.indicators.items():
            stmt = stmt.where(*self._sql_conditions(iv.c[column], cond))
        with self._engine.connect() as conn:
            rows = [dict(row._mapping) for row in conn.execute(stmt)]
        return [r for r in rows if rule.accepts_details(r["details"])]    # JSON fields are checked in Python

    def mark_sent(self, rows: list[dict], channel: str, sent_at: int) -> None:
        records = [{"exchange": r["exchange"], "symbol": r["symbol"], "timeframe": r["timeframe"],
                    "ts": r["ts"], "strategy": r["strategy"],
                    "strategy_version": r["strategy_version"],
                    "channel": channel, "sent_at": sent_at} for r in rows]
        with self._engine.begin() as conn:
            conn.execute(insert(n), records)

    @staticmethod
    def _sql_conditions(column, cond: Condition) -> list:
        parts = []
        if cond.min is not None:
            parts.append(column >= cond.min)
        if cond.max is not None:
            parts.append(column <= cond.max)
        if cond.gt is not None:
            parts.append(column > cond.gt)
        if cond.lt is not None:
            parts.append(column < cond.lt)
        if cond.eq is not None:
            parts.append(column == cond.eq)
        if cond.one_of:
            parts.append(column.in_(cond.one_of))
        return parts