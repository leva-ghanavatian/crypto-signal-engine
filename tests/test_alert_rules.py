import json
import logging

import pytest
import yaml
from sqlalchemy import create_engine, insert
from sqlalchemy.pool import StaticPool

from signal_engine.config.settings import PROJECT_ROOT
from signal_engine.domain.alert_rules import AlertRule, Condition, parse_condition, parse_rules
from signal_engine.notifications.service import SignalNotifier
from signal_engine.storage.notification_repository import NotificationRepository
from signal_engine.storage.tables import indicator_values, metadata, notifications_sent, raw_candles, signals

TS, TF = 1_700_000_000, 3600


# ---------- pure rule logic ----------

def test_condition_forms():
    assert parse_condition("x", {"min": 1.5}).holds(1.5) and not parse_condition("x", {"min": 1.5}).holds(1.4)
    assert parse_condition("x", {"min": 1, "max": 5}).holds(3) and not parse_condition("x", {"min": 1, "max": 5}).holds(6)
    assert parse_condition("x", "STRONG").holds("STRONG") and not parse_condition("x", "STRONG").holds("WEAK")
    assert parse_condition("x", ["A", "B"]).holds("B") and not parse_condition("x", ["A", "B"]).holds("C")
    assert not Condition(min=0).holds(None) and not Condition(min=0).holds(float("nan"))
    with pytest.raises(ValueError):
        parse_condition("x", {"minimum": 1})


def test_details_conditions_use_dotted_paths_and_reject_bad_json():
    rule = AlertRule("r", details={"subsystem_scores.divergence": Condition(min=1)})
    assert rule.accepts_details(json.dumps({"subsystem_scores": {"divergence": 20}}))
    assert not rule.accepts_details(json.dumps({"subsystem_scores": {"divergence": 0}}))
    assert not rule.accepts_details(json.dumps({"other": 1}))
    assert not rule.accepts_details("NaN{")
    assert AlertRule("plain").accepts_details(None)


def test_parse_rules_catches_typos_and_skips_disabled():
    cfg = {"defaults": {"max_age_candles": 3}, "rules": [
        {"name": "a", "strategy": "momentum", "signals": ["STRONG_BUY"]},
        {"name": "off", "enabled": False, "strategy": "oversold"}]}
    rules = parse_rules(cfg)
    assert [r.name for r in rules] == ["a"] and rules[0].max_age_candles == 3
    with pytest.raises(ValueError, match="unknown keys"):
        parse_rules({"rules": [{"name": "a", "signal": ["X"]}]})
    with pytest.raises(ValueError, match="unknown indicator"):
        parse_rules({"rules": [{"name": "a", "indicators": {"rsi_15": {"max": 30}}}]})
    with pytest.raises(ValueError, match="duplicate"):
        parse_rules({"rules": [{"name": "a"}, {"name": "a"}]})


def test_shipped_rules_file_is_valid():
    cfg = yaml.safe_load((PROJECT_ROOT / "configs" / "alert_rules.yaml").read_text(encoding="utf-8"))
    rules = parse_rules(cfg)
    assert {r.strategies[0] for r in rules if r.strategies} >= {"momentum", "macd_analysis", "oversold"}


# ---------- database queries (sqlite stands in for SQL Server) ----------

@pytest.fixture
def engine():
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    metadata.create_all(eng)
    return eng


def put(engine, symbol, strategy, signal, score, details=None, rsi=None, ts=TS, version="1", close=100.0):
    key = dict(exchange="nobitex", symbol=symbol, timeframe=60, ts=ts)
    with engine.begin() as conn:
        conn.execute(insert(signals), [dict(**key, strategy=strategy, strategy_version=version, signal=signal,
                                            score=score, details=json.dumps(details or {}))])
        if not conn.execute(raw_candles.select().where(raw_candles.c.symbol == symbol,
                                                       raw_candles.c.ts == ts)).first():
            conn.execute(insert(raw_candles), [dict(**key, open=close, high=close, low=close, close=close, volume=1.0)])
            conn.execute(insert(indicator_values), [dict(**key, open=close, high=close, low=close, close=close,
                                                          volume=1.0, rsi_14=rsi)])


def pending(engine, rule, channel="telegram", since=0):
    return NotificationRepository(engine).find_pending("nobitex", 60, rule, since, channel)


def test_label_score_and_strategy_filters(engine):
    put(engine, "AAAIRT", "momentum", "STRONG_BUY", 0.8)
    put(engine, "BBBIRT", "momentum", "BUY", 0.8)                   # wrong label
    put(engine, "CCCIRT", "momentum", "STRONG_BUY", 0.6)            # score too low
    put(engine, "DDDIRT", "bollinger", "STRONG_BUY", 0.9)           # other strategy
    rule = AlertRule("m", strategies=("momentum",), signals=("STRONG_BUY",), min_score=0.75)
    assert [r["symbol"] for r in pending(engine, rule)] == ["AAAIRT"]
    rest = AlertRule("rest", signals=("STRONG_BUY",), exclude_strategies=("momentum",))
    assert [r["symbol"] for r in pending(engine, rest)] == ["DDDIRT"]


def test_abs_score_lets_signed_divergence_scores_through(engine):
    put(engine, "AAAIRT", "divergence_detection", "BUY", 0.8)
    put(engine, "BBBIRT", "divergence_detection", "SELL", -0.9)
    plain = AlertRule("d", strategies=("divergence_detection",), min_score=0.75)
    absr = AlertRule("d", strategies=("divergence_detection",), min_score=0.75, abs_score=True)
    assert [r["symbol"] for r in pending(engine, plain)] == ["AAAIRT"]
    assert {r["symbol"] for r in pending(engine, absr)} == {"AAAIRT", "BBBIRT"}


def test_indicator_and_details_conditions(engine):
    put(engine, "AAAIRT", "oversold", "BUY", 1.0, rsi=25)
    put(engine, "BBBIRT", "oversold", "BUY", 1.0, rsi=38)
    put(engine, "CCCIRT", "momentum", "STRONG_BUY", 0.9, details={"real_volume_ratio": 2.0})
    put(engine, "DDDIRT", "momentum", "STRONG_BUY", 0.9, details={"real_volume_ratio": 1.1})
    ind = AlertRule("o", strategies=("oversold",), indicators={"rsi_14": Condition(max=30)})
    det = AlertRule("m", strategies=("momentum",), details={"real_volume_ratio": Condition(min=1.5)})
    assert [r["symbol"] for r in pending(engine, ind)] == ["AAAIRT"]
    assert [r["symbol"] for r in pending(engine, det)] == ["CCCIRT"]


def test_old_signals_and_already_sent_are_skipped_per_channel(engine):
    put(engine, "AAAIRT", "momentum", "STRONG_BUY", 0.9, ts=TS)
    put(engine, "BBBIRT", "momentum", "STRONG_BUY", 0.9, ts=TS + 5 * TF)
    rule = AlertRule("m", strategies=("momentum",))
    assert [r["symbol"] for r in pending(engine, rule, since=TS + TF)] == ["BBBIRT"]       # AAA is too old
    rows = pending(engine, rule)
    NotificationRepository(engine).mark_sent(rows, "telegram", 1)
    assert pending(engine, rule, "telegram") == []
    assert len(pending(engine, rule, "email")) == 2                                        # other channel unaffected


# ---------- notifier ----------

class Chan:
    name = "telegram"

    def __init__(self):
        self.sent = []

    def send(self, text, subject=""):
        self.sent.append((subject, text))


def test_notifier_runs_all_rules_and_sends_each_signal_once(engine, monkeypatch):
    monkeypatch.setattr("signal_engine.notifications.service.time.time", lambda: TS + TF + 60)
    monkeypatch.setattr("signal_engine.notifications.service.time.sleep", lambda s: None)
    put(engine, "AAAIRT", "momentum", "STRONG_BUY", 0.9, details={"real_volume_ratio": 2.0})
    put(engine, "AAAIRT", "bollinger", "TRIGGER_BUY_EXECUTION", 0.8)
    put(engine, "BBBIRT", "momentum", "STRONG_BUY", 0.9, details={"real_volume_ratio": 1.0})   # fails rule
    rules = [AlertRule("m", strategies=("momentum",), signals=("STRONG_BUY",),
                       details={"real_volume_ratio": Condition(min=1.5)}),
             AlertRule("m_again", strategies=("momentum",)),                                    # overlaps rule 1
             AlertRule("b", strategies=("bollinger",), signals=("TRIGGER_BUY_EXECUTION",))]
    chan = Chan()
    notifier = SignalNotifier(NotificationRepository(engine), [chan], rules)
    assert notifier.notify_new("nobitex", 60) == 2        # AAAIRT (2 strategies, one message) + BBBIRT via rule 2
    assert sum("AAAIRT" in text for _, text in chan.sent) == 1
    assert notifier.notify_new("nobitex", 60) == 0        # everything already marked as sent
    with engine.connect() as conn:
        assert len(conn.execute(notifications_sent.select()).all()) == 3


def test_preview_ignores_sent_flags_and_freshness_and_sends_nothing(engine, monkeypatch):
    monkeypatch.setattr("signal_engine.notifications.service.time.time", lambda: TS + 10 * TF)
    put(engine, "AAAIRT", "momentum", "STRONG_BUY", 0.9, ts=TS)              # 10 candles old: too old for an alert
    put(engine, "BBBIRT", "momentum", "STRONG_BUY", 0.9, ts=TS + 9 * TF)
    repo = NotificationRepository(engine)
    repo.mark_sent(pending(engine, AlertRule("x", strategies=("momentum",)), since=TS + 9 * TF), "telegram", 1)
    chan = Chan()
    notifier = SignalNotifier(repo, [chan], [AlertRule("m", strategies=("momentum",), max_age_candles=2)])
    rows = notifier.preview("nobitex", 60, hours=48)
    assert [r["symbol"] for r in rows] == ["BBBIRT", "AAAIRT"]              # newest first, nothing hidden
    assert chan.sent == [] and notifier.notify_new("nobitex", 60) == 0      # the real path still sends nothing here