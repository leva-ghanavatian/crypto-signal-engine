"""Pure alert-rule model: what makes a stored signal 'very good'. No I/O.

A rule picks signals of one strategy (or several) by label and score, and can add extra
conditions on the indicator values of that candle and on the strategy's `details` JSON.
"""
import json
from dataclasses import dataclass, field

from signal_engine.domain.indicator_columns import INDICATOR_COLUMNS, RAW_COLUMNS

INDICATOR_FIELDS = frozenset(RAW_COLUMNS) | frozenset(INDICATOR_COLUMNS)
_RULE_KEYS = {"name", "enabled", "strategy", "strategies", "exclude_strategies", "version", "signals",
              "min_score", "abs_score", "max_age_candles", "indicators", "details", "flags", "query"}

_CONDITION_KEYS = {"min", "max", "gt", "lt", "eq", "in"}
FLAGS = frozenset({"fresh_hist_cross", "hist_turning_up"})     # conditions comparing two values
QUERY_KEYS = frozenset({"exchange", "timeframe", "symbol", "from_ts", "to_ts", "max_age_candles",
                        "only_unsent", "channel", "sort_by", "sort_dir", "limit", "offset"})


@dataclass(frozen=True)
class Condition:
    """min/max compare numbers (inclusive), eq/one_of compare exact values (labels or numbers)."""
    min: float | None = None
    max: float | None = None
    eq: object = None
    one_of: tuple = ()
    gt: float | None = None
    lt: float | None = None

    def holds(self, value) -> bool:
        if value is None or isinstance(value, (dict, list)):
            return False
        if any(x is not None for x in (self.min, self.max, self.gt, self.lt)):
            try:
                number = float(value)
            except (TypeError, ValueError):
                return False
            if number != number:                                   # NaN never passes
                return False
            if self.min is not None and number < self.min:
                return False
            if self.max is not None and number > self.max:
                return False
            if self.gt is not None and number <= self.gt:
                return False
            if self.lt is not None and number >= self.lt:
                return False
        if self.eq is not None and value != self.eq:
            return False
        return not self.one_of or value in self.one_of


def parse_condition(where: str, spec) -> Condition:
    if isinstance(spec, dict):
        unknown = set(spec) - _CONDITION_KEYS
        if unknown:
            raise ValueError(f"{where}: unknown condition keys {sorted(unknown)} (use min, max, gt, lt, eq, in)")
        return Condition(min=spec.get("min"), max=spec.get("max"), eq=spec.get("eq"),
                         one_of=tuple(spec.get("in") or ()),
                         gt=spec.get("gt"), lt=spec.get("lt"))
    if isinstance(spec, (list, tuple)):
        return Condition(one_of=tuple(spec))
    return Condition(eq=spec)


def _dig(obj, path: str):
    """'subsystem_scores.divergence' -> obj['subsystem_scores']['divergence'] (None if missing)."""
    for part in path.split("."):
        if not isinstance(obj, dict) or part not in obj:
            return None
        obj = obj[part]
    return obj


@dataclass(frozen=True)
class AlertRule:
    name: str
    strategies: tuple[str, ...] = ()               # empty = any strategy
    exclude_strategies: tuple[str, ...] = ()
    version: str | None = None                     # None = any strategy version
    signals: tuple[str, ...] = ()                  # empty = any label
    min_score: float | None = None
    abs_score: bool = False                        # compare |score| (divergence scores are signed)
    max_age_candles: int = 2                       # never alert on signals older than this
    indicators: dict[str, Condition] = field(default_factory=dict)   # columns of indicator_values
    details: dict[str, Condition] = field(default_factory=dict)      # keys inside signals.details JSON
    flags: tuple[str, ...] = ()                    # names from FLAGS
    query: dict = field(default_factory=dict)      # SQL-file defaults only; the notifier ignores them

    def accepts_details(self, details_text: str | None) -> bool:
        turning_up = "hist_turning_up" in self.flags
        if not self.details and not turning_up:
            return True
        try:
            payload = json.loads(details_text or "")
        except (TypeError, ValueError):
            return False
        if turning_up:
            now, prev = _dig(payload, "macd_hist"), _dig(payload, "previous_macd_hist")
            if now is None or prev is None or float(now) <= float(prev):
                return False
        return all(cond.holds(_dig(payload, path)) for path, cond in self.details.items())


def _names(value) -> tuple[str, ...]:
    if value is None:
        return ()
    return (value,) if isinstance(value, str) else tuple(str(v) for v in value)


def parse_query(where: str, spec) -> dict:
    query = dict(spec or {})
    unknown = set(query) - QUERY_KEYS
    if unknown:
        raise ValueError(f"{where}: unknown query keys {sorted(unknown)}")
    return query


def parse_rules(cfg: dict, default_max_age: int = 2) -> list[AlertRule]:
    """Build rules from the parsed YAML. Typos fail loudly instead of silently alerting on everything."""
    defaults = cfg.get("defaults") or {}
    rules, seen = [], set()
    for item in cfg.get("rules") or []:
        name = item.get("name")
        if not name:
            raise ValueError("every alert rule needs a name")
        if name in seen:
            raise ValueError(f"duplicate alert rule name: {name!r}")
        seen.add(name)
        unknown = set(item) - _RULE_KEYS
        if unknown:
            raise ValueError(f"rule {name!r}: unknown keys {sorted(unknown)}")
        if item.get("enabled", True) is False:
            continue
        indicators = {f: parse_condition(f"rule {name!r} indicators.{f}", spec)
                      for f, spec in (item.get("indicators") or {}).items()}
        bad = set(indicators) - INDICATOR_FIELDS
        if bad:
            raise ValueError(f"rule {name!r}: unknown indicator columns {sorted(bad)}")
        flags = _names(item.get("flags"))
        if set(flags) - FLAGS:
            raise ValueError(f"rule {name!r}: unknown flags {sorted(set(flags) - FLAGS)}")
        rules.append(AlertRule(
            name=name,
            strategies=_names(item.get("strategies", item.get("strategy"))),
            exclude_strategies=_names(item.get("exclude_strategies")),
            version=None if item.get("version") is None else str(item["version"]),
            signals=_names(item.get("signals")),
            min_score=item.get("min_score", defaults.get("min_score")),
            abs_score=bool(item.get("abs_score", False)),
            max_age_candles=int(item.get("max_age_candles", defaults.get("max_age_candles", default_max_age))),
            indicators=indicators,
            details={p: parse_condition(f"rule {name!r} details.{p}", spec)
                     for p, spec in (item.get("details") or {}).items()},
            flags=flags,
            query={**parse_query("defaults", defaults.get("query")),
                   **parse_query(f"rule {name!r}", item.get("query"))},
        ))
    return rules