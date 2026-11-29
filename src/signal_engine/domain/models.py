from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Candle:
    exchange: str
    symbol: str
    timeframe: int      # minutes
    ts: int             # open time, UTC epoch seconds
    open: float
    high: float
    low: float
    close: float
    volume: float

    @property
    def close_ts(self) -> int:
        return self.ts + self.timeframe * 60

    def is_closed(self, now_ts: int) -> bool:
        """A candle still forming must never be stored or analysed (it repaints)."""
        return self.close_ts <= now_ts