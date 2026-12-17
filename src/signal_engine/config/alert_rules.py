import logging
from pathlib import Path

import yaml

from signal_engine.config.settings import get_settings
from signal_engine.domain.alert_rules import AlertRule, parse_rules

logger = logging.getLogger(__name__)


def _split(text: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in text.split(",") if x.strip())


def legacy_rule() -> AlertRule:
    """The old global NOTIFY_* settings expressed as one rule (used when no rules file exists)."""
    s = get_settings()
    return AlertRule(name="legacy", strategies=_split(s.notify_strategies), signals=_split(s.notify_signals),
                     min_score=s.notify_min_score, max_age_candles=s.notify_max_age_candles)


def load_alert_rules(path: Path | None = None) -> list[AlertRule]:
    s = get_settings()
    path = Path(path or s.alert_rules_path)
    if not path.exists():
        logger.warning("%s not found; falling back to the NOTIFY_* settings", path)
        return [legacy_rule()]
    rules = parse_rules(yaml.safe_load(path.read_text(encoding="utf-8")) or {}, s.notify_max_age_candles)
    if not rules:
        logger.warning("no enabled alert rules in %s: no signal alerts will be sent", path)
    return rules
