import json
import re

import pytest

from signal_engine import sql_queries as q
from signal_engine.config.settings import PROJECT_ROOT
from signal_engine.domain.alert_rules import AlertRule, Condition, parse_rules


def rules_from(*items):
    return parse_rules({"rules": list(items)})


def declared(text: str, name: str) -> str:
    """The default value of `DECLARE @name ... = <default>;`."""
    line = next(l for l in text.splitlines() if re.match(rf"DECLARE @{name}\b", l))
    return line.split("--")[0].split("=", 1)[1].strip().rstrip(";")


def test_shipped_rules_map_onto_sql_parameters():
    out = q.render_all()
    assert len(out) == len(q.SPECS)
    assert all(text.startswith("-- GENERATED") for text in out.values())


def test_defaults_follow_the_alert_rule():
    rules = rules_from({"name": "m", "strategy": "momentum", "signals": ["STRONG_BUY", "BUY"], "min_score": 0.8,
                        "details": {"real_volume_ratio": {"min": 2.0}, "momentum_velocity_tier": "EXPLOSIVE_SURGE"},
                        "indicators": {"rsi_14": {"max": 55}}})
    text = q.render_all(rules)["Momentum_signals.sql"]
    assert declared(text, "signal_labels") == "'STRONG_BUY,BUY'"
    assert declared(text, "min_score") == "0.8"
    assert declared(text, "min_volume_ratio") == "2.0"
    assert declared(text, "velocity_tier") == "'EXPLOSIVE_SURGE'"
    assert declared(text, "max_rsi") == "55"
    assert declared(text, "min_accel") == "NULL"                  # not part of the rule: no filter


def test_strategy_without_a_rule_gets_no_filters():
    text = q.render_all([])["Bollinger_signals.sql"]
    assert declared(text, "signal_labels") == "NULL" and declared(text, "min_score") == "NULL"
    assert "No alert rule exists" in text


def test_version_is_pinned_to_the_current_strategy_version():
    text = q.render_all([])["MasterAggregator_signals.sql"]
    assert declared(text, "strategy_version") == "'2'"


def test_condition_without_a_sql_parameter_is_rejected():
    rules = rules_from({"name": "m", "strategy": "momentum", "details": {"made_up_field": {"min": 1}}})
    with pytest.raises(ValueError, match="no parameter"):
        q.render_all(rules)


def test_label_with_quote_is_escaped():
    assert q._sql_str("it's") == "'it''s'"


def test_checked_in_sql_files_are_up_to_date():
    folder = PROJECT_ROOT / "sql" / "queries"
    if not folder.exists():
        pytest.skip("sql/queries has not been generated yet")
    stale = [name for name, text in q.render_all().items()
             if not (folder / name).exists() or (folder / name).read_text(encoding="utf-8") != text]
    assert not stale, f"run `python -m signal_engine.cli sql-queries`: out of date -> {stale}"