import yaml

from signal_engine.config.settings import PROJECT_ROOT
from signal_engine.strategies.base import Strategy

from signal_engine.strategies.composite import (
    CompositeStrategy,
    Thresholds,
)


def load_strategies(path=PROJECT_ROOT / "configs" / "strategies.yaml") -> list[Strategy]:
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    strategies: list[Strategy] = []
    for item in cfg["strategies"]:
        if item.get("enabled", True) is False:
            continue
        kind = item.get("type", "composite")
        if kind != "composite":
            raise ValueError(f"unknown strategy type {kind!r} for {item['name']!r}")
        strategies.append(CompositeStrategy(
            name=item["name"], version=str(item["version"]), weights=item["weights"],
            thresholds=Thresholds(**item.get("thresholds", {})),
            min_weight_coverage=item.get("min_weight_coverage", 0.8)))
    return strategies