import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from signal_engine.backtest.engine import BacktestParams
from signal_engine.backtest.service import BacktestService
from signal_engine.domain.models import Candle
from signal_engine.reporting import format_backtest
from signal_engine.storage.candle_repository import CandleRepository
from signal_engine.storage.signal_repository import SignalRepository
from signal_engine.storage.symbol_repository import SymbolRepository
from signal_engine.storage.tables import metadata

START, TF, N = 1_785_821_400, 3600, 400


@pytest.fixture
def repos():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    metadata.create_all(engine)
    candles, signals, symbols = CandleRepository(engine), SignalRepository(engine), SymbolRepository(engine)
    rng = np.random.default_rng(8)
    for sym in ("AAAIRT", "BBBIRT"):
        symbols.upsert("nobitex", sym, True)
        close = 100 * np.exp(np.cumsum(rng.normal(0, .01, N)))
        op = np.r_[close[0], close[:-1]]
        candles.insert_missing([Candle("nobitex", sym, 60, START + i * TF, op[i], max(op[i], close[i]) * 1.003,
                                       min(op[i], close[i]) * .997, close[i], 10.0) for i in range(N)])
        labels = rng.choice(["BUY", "SELL", "NEUTRAL"], size=N, p=[.1, .1, .8])
        df = pd.DataFrame({"ts": START + np.arange(N) * TF, "signal": labels, "score": 0.3, "details": "{}"})
        signals.insert_missing("nobitex", sym, 60, "composite", "1", df)
    symbols.upsert("nobitex", "NOSIGIRT", True)                  # active symbol without data: must be skipped
    return candles, signals, symbols


def test_service_runs_split_and_report(repos):
    result = BacktestService(*repos).run("nobitex", "composite", "1", BacktestParams(), split=0.7)
    assert result.symbols_tested == 2 and len(result.trades) > 10 and len(result.baseline) > len(result.trades)
    assert set(result.parts) == {"in_sample", "out_of_sample"}
    n_parts = sum(p["strategy"].get("trades", 0) for p in result.parts.values())
    assert n_parts == result.summary["trades"]                    # every trade falls in exactly one half
    ins, oos = result.trades[result.trades["entry_ts"] < result.split_ts], result.trades[result.trades["entry_ts"] >= result.split_ts]
    assert len(ins) + len(oos) == len(result.trades)
    text = format_backtest(result)
    assert "EDGE vs BASELINE" in text and "out-of-sample" in text and "not a portfolio equity curve" in text


def test_wrong_strategy_version_yields_empty_result(repos):
    result = BacktestService(*repos).run("nobitex", "composite", "999", BacktestParams())
    assert result.symbols_tested == 0 and result.trades.empty and result.summary == {"trades": 0}
    assert "Fewer than 30 trades" in format_backtest(result)


def test_invalid_split_is_rejected(repos):
    with pytest.raises(ValueError):
        BacktestService(*repos).run("nobitex", "composite", "1", BacktestParams(), split=1.5)