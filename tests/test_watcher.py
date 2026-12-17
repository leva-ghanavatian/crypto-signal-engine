import time

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from signal_engine.config import settings as settings_module
from signal_engine.domain.indicator_columns import INDICATOR_COLUMNS, RAW_COLUMNS
from signal_engine.domain.trade_plan import plan_trade
from signal_engine.pipeline.watch import PositionWatcher
from signal_engine.storage.indicator_repository import IndicatorRepository
from signal_engine.storage.position_repository import PositionRepository
from signal_engine.storage.signal_repository import SignalRepository
from signal_engine.storage.tables import metadata

TF = 3600


class FakeChannel:
    def __init__(self, name="telegram", fail=False):
        self.name, self.fail, self.sent = name, fail, []

    def send(self, text, subject=None):
        if self.fail:
            raise RuntimeError("channel down")
        self.sent.append((subject, text))


@pytest.fixture(autouse=True)
def settings_env(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setenv("TIMEFRAME", "60")
    settings_module.get_settings.cache_clear()
    yield
    settings_module.get_settings.cache_clear()


@pytest.fixture
def repos():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    metadata.create_all(engine)
    return PositionRepository(engine), IndicatorRepository(engine), SignalRepository(engine)


def put_candles(ind_repo, symbol, start_ts, candles):
    """candles: list of (high, low, close). Every indicator column is NaN."""
    df = pd.DataFrame(candles, columns=["high", "low", "close"])
    df["open"], df["volume"] = df["close"], 1.0
    df["ts"] = [start_ts + i * TF for i in range(len(df))]
    for col in INDICATOR_COLUMNS:
        df[col] = np.nan
    ind_repo.insert_missing("nobitex", symbol, 60, df[["ts", *RAW_COLUMNS, *INDICATOR_COLUMNS]])


def add_position(pos_repo, opened_at, **kw):
    plan = plan_trade(100.0, 10.0, 5.0, 3.0, fee_rate=0.0035)
    values = dict(exchange="nobitex", symbol="BTCIRT", entry_price=100.0, quantity=10.0, fee_rate=0.0035,
                  tp_pct=5.0, sl_pct=3.0, trail_pct=None, tp_price=plan.take_profit_price,
                  sl_price=plan.stop_loss_price, break_even_price=plan.break_even_price,
                  expected_net_profit=plan.net_profit, expected_net_loss=plan.net_loss,
                  opened_at=opened_at, highest_price=100.0)
    values.update(kw)
    return pos_repo.add(**values)


def make_watcher(repos, *channels):
    pos, ind, sig = repos
    return PositionWatcher(pos, ind, sig, list(channels))


def now_slot_start():
    """Open time of the most recent fully closed candle, so 'now' is just after its close."""
    return (int(time.time()) // TF) * TF - TF


def test_snapshot_digest_and_dedup(repos):
    pos_repo, ind_repo, _ = repos
    last = now_slot_start()
    opened = last - TF + 1800                                   # bought mid-way through the previous candle
    pid = add_position(pos_repo, opened)
    put_candles(ind_repo, "BTCIRT", last - 2 * TF, [(101, 99, 100), (101, 99, 100), (102, 100, 101.5)])
    ch = FakeChannel()
    watcher = make_watcher(repos, ch)

    r = watcher.watch("nobitex")
    assert r.checked == 1 and r.messages == 1
    subject, text = ch.sent[0]
    assert "BTCIRT" in text and "P/L after fees" in text and subject.startswith("Watchlist update")
    snap = pos_repo.last_snapshot(pid)
    assert snap["ts"] == last and snap["close_price"] == 101.5 and snap["net_pnl_pct"] < 0.015

    assert watcher.watch("nobitex").messages == 0                # same hour, nothing new: silence
    assert watcher.watch("nobitex", force_digest=True).messages == 1


def test_take_profit_alert_is_sent_once_and_survives_a_channel_outage(repos):
    pos_repo, ind_repo, _ = repos
    last = now_slot_start()
    pid = add_position(pos_repo, last - TF + 1800)
    put_candles(ind_repo, "BTCIRT", last - 2 * TF, [(101, 99, 100), (101, 99, 100), (106, 101, 102)])
    down, up = FakeChannel("email", fail=True), FakeChannel("telegram")
    watcher = make_watcher(repos, down, up)

    watcher.watch("nobitex")
    assert len(up.sent) == 1 and up.sent[0][0].startswith("🚨") and "Take-profit reached" in up.sent[0][1]
    assert pos_repo.get(pid)["tp_hit_ts"] == last               # state persisted although email failed

    down.fail = False
    watcher.watch("nobitex")                                    # email recovers: it still gets the alert
    assert len(down.sent) == 1 and "Take-profit reached" in down.sent[0][1]
    assert len(up.sent) == 1                                    # telegram is not spammed again
    watcher.watch("nobitex", force_digest=True)
    assert "Take-profit reached" not in up.sent[-1][1]          # a digest does not repeat a delivered alert


def test_sell_signal_triggers_an_alert(repos):
    pos_repo, ind_repo, sig_repo = repos
    last = now_slot_start()
    add_position(pos_repo, last - TF + 1800)
    put_candles(ind_repo, "BTCIRT", last - 2 * TF, [(101, 99, 100), (101, 99, 100), (101, 99.5, 100.5)])
    sig_repo.insert_missing("nobitex", "BTCIRT", 60, "composite", "1", pd.DataFrame(
        {"ts": [last], "signal": ["STRONG_SELL"], "score": [-0.8], "details": ["{}"]}))
    ch = FakeChannel()
    make_watcher(repos, ch).watch("nobitex")
    assert "Sell signal: composite: STRONG_SELL" in ch.sent[0][1]


def test_symbol_without_candles_is_flagged_in_the_digest_and_does_not_crash(repos):
    pos_repo, _, _ = repos
    add_position(pos_repo, int(time.time()) - 100, symbol="NEWIRT")
    ch = FakeChannel()
    r = make_watcher(repos, ch).watch("nobitex")
    assert r.checked == 1 and "No candles stored" in ch.sent[0][1]


def test_closed_positions_are_not_watched(repos):
    pos_repo, _, _ = repos
    pid = add_position(pos_repo, int(time.time()) - 100)
    pos_repo.close(pid, 105.0, int(time.time()), "MANUAL")
    ch = FakeChannel()
    assert make_watcher(repos, ch).watch("nobitex").checked == 0 and ch.sent == []
