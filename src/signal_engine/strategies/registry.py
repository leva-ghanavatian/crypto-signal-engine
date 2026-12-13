
import yaml

from signal_engine.config.settings import PROJECT_ROOT
from signal_engine.strategies.base import Strategy

from signal_engine.strategies.composite import (
    CompositeStrategy,
    Thresholds,
)

from signal_engine.strategies.bb_squeeze_duration import (
    BollingerSqueezeDurationStrategy,
)
from signal_engine.strategies.bollinger import BollingerStrategy
from signal_engine.strategies.divergence_detection import (
    DivergenceDetectionStrategy,
)
from signal_engine.strategies.high_gain_scanner import (
    HighGainScannerStrategy,
)
from signal_engine.strategies.macd_analysis import MacdAnalysisStrategy
from signal_engine.strategies.macd_crossover_quality import (
    MACDCrossoverQualityStrategy,
)
from signal_engine.strategies.master_signal_aggregator import (
    MasterSignalAggregatorStrategy,
)
from signal_engine.strategies.momentum import MomentumStrategy
from signal_engine.strategies.oversold import OversoldStrategy


# All standalone strategies available to the application.
BUILTIN_STRATEGIES = {
    "bb_squeeze_duration": BollingerSqueezeDurationStrategy,
    "bollinger": BollingerStrategy,
    "divergence_detection": DivergenceDetectionStrategy,
    "high_gain_scanner": HighGainScannerStrategy,
    "macd_analysis": MacdAnalysisStrategy,
    "macd_crossover_quality": MACDCrossoverQualityStrategy,
    "master_signal_aggregator": MasterSignalAggregatorStrategy,
    "momentum": MomentumStrategy,
    "oversold": OversoldStrategy,
}


def create_builtin_strategy(name: str) -> Strategy:
    strategy_class = BUILTIN_STRATEGIES.get(name)

    if strategy_class is None:
        raise ValueError(
            f"Unknown built-in strategy: {name!r}. "
            f"Available strategies: {sorted(BUILTIN_STRATEGIES)}"
        )

    # Detect both bullish and bearish divergences.
    if name == "divergence_detection":
        return strategy_class(
            direction="ALL",
            divergence_class="ALL",
        )

    return strategy_class()


def load_strategies(
    path=PROJECT_ROOT / "configs" / "strategies.yaml",
) -> list[Strategy]:

    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))

    if not isinstance(cfg, dict) or not isinstance(cfg.get("strategies"), list):
        raise ValueError(
            "strategies.yaml must contain a 'strategies' list."
        )

    strategies: list[Strategy] = []
    registered_names = set()

    for item in cfg["strategies"]:

        if item.get("enabled", True) is False:
            continue

        name = item["name"]
        kind = item.get("type", "composite")

        if name in registered_names:
            raise ValueError(
                f"Duplicate strategy name in strategies.yaml: {name!r}"
            )

        if kind == "composite":

            strategy = CompositeStrategy(
                name=name,
                version=str(item["version"]),
                weights=item["weights"],
                thresholds=Thresholds(
                    **item.get("thresholds", {})
                ),
                min_weight_coverage=item.get(
                    "min_weight_coverage",
                    0.8,
                ),
            )

        elif kind == "builtin":

            strategy = create_builtin_strategy(name)

        else:
            raise ValueError(
                f"Unknown strategy type {kind!r} for {name!r}"
            )

        if strategy.name != name:
            raise ValueError(
                f"Configured name {name!r} does not match "
                f"the strategy's internal name {strategy.name!r}"
            )

        strategies.append(strategy)
        registered_names.add(name)

    if not strategies:
        raise ValueError(
            "No enabled strategies found in strategies.yaml"
        )

    return strategies
