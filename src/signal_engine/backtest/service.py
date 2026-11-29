import logging
from dataclasses import dataclass, field

import pandas as pd

from signal_engine.backtest.engine import (TRADE_COLUMNS, BacktestParams, edge_vs_baseline,
                                           simulate, summarize)
from signal_engine.storage.candle_repository import CandleRepository
from signal_engine.storage.signal_repository import SignalRepository
from signal_engine.storage.symbol_repository import SymbolRepository

logger = logging.getLogger(__name__)


@dataclass
class BacktestResult:
    strategy: str
    version: str
    params: BacktestParams
    symbols_tested: int
    period: tuple[int, int] | None
    trades: pd.DataFrame
    baseline: pd.DataFrame
    summary: dict
    baseline_summary: dict
    edge: dict
    split_ts: int | None = None
    parts: dict[str, dict] = field(default_factory=dict)   # "in_sample"/"out_of_sample" -> {strategy, baseline, edge}


class BacktestService:
    def __init__(self, candles: CandleRepository, signals: SignalRepository, symbols: SymbolRepository) -> None:
        self._candles, self._signals, self._symbols = candles, signals, symbols

    def run(self, exchange: str, strategy: str, version: str, params: BacktestParams,
            split: float | None = None) -> BacktestResult:
        if split is not None and not 0 < split < 1:
            raise ValueError("split must be a fraction in (0, 1)")
        trades, baseline, tested = [], [], 0
        ts_min = ts_max = None
        for symbol in self._symbols.get_active(exchange):
            candles = self._candles.load_window(exchange, symbol, params.timeframe, 0)
            signals = self._signals.load(exchange, symbol, params.timeframe, strategy, version)
            if len(candles) < 2 or signals.empty:
                continue
            tested += 1
            lo, hi = int(candles["ts"].min()), int(candles["ts"].max())
            ts_min = lo if ts_min is None else min(ts_min, lo)
            ts_max = hi if ts_max is None else max(ts_max, hi)
            trades.append(simulate(symbol, candles, signals, params))
            baseline.append(simulate(symbol, candles, signals, params, baseline=True))

        trades_df = pd.concat(trades, ignore_index=True) if trades else pd.DataFrame(columns=TRADE_COLUMNS)
        base_df = pd.concat(baseline, ignore_index=True) if baseline else pd.DataFrame(columns=TRADE_COLUMNS)
        s, b = summarize(trades_df), summarize(base_df)
        result = BacktestResult(strategy, version, params, tested,
                                (ts_min, ts_max) if ts_min is not None else None,
                                trades_df, base_df, s, b, edge_vs_baseline(s, b))

        if split is not None and ts_min is not None and ts_max > ts_min:
            result.split_ts = int(ts_min + split * (ts_max - ts_min))
            for name, mask_fn in (("in_sample", lambda d: d["entry_ts"] < result.split_ts),
                                  ("out_of_sample", lambda d: d["entry_ts"] >= result.split_ts)):
                ps, pb = summarize(trades_df[mask_fn(trades_df)]), summarize(base_df[mask_fn(base_df)])
                result.parts[name] = {"strategy": ps, "baseline": pb, "edge": edge_vs_baseline(ps, pb)}
        logger.info("backtest: %d symbols, %d trades (baseline %d)", tested, len(trades_df), len(base_df))
        return result