"""Generates the parameterised SQL Server query files in sql/queries/ from configs/alert_rules.yaml.

The alert rules are the single source of truth for "what is a very good signal". Each query's
parameter defaults (labels, minimum score, strategy-specific thresholds, strategy version) are
filled from the matching rule, so running a query with its defaults shows what the notifier would
pick, and the two can never drift apart. Regenerate with:  python -m signal_engine.cli sql-queries
"""
import logging
from dataclasses import dataclass
from pathlib import Path

import yaml

from signal_engine.config.settings import PROJECT_ROOT, get_settings
from signal_engine.domain.alert_rules import AlertRule, parse_query, parse_rules
from signal_engine.strategies.registry import BUILTIN_STRATEGIES

logger = logging.getLogger(__name__)

OUT_DIR = PROJECT_ROOT / "sql" / "queries"
_SQL_OPS = {"min": ">=", "max": "<=", "eq": "=", "gt": ">", "lt": "<"}


@dataclass(frozen=True)
class P:
    """One strategy-specific query parameter.

    maps=(source, key, op) ties it to an alert-rule condition: source is 'details' (key inside the
    signal's JSON) or 'indicator' (a column of indicator_values), op is min / max / gt / lt / eq / in.
    The WHERE line is then generated. Without maps the parameter is a plain flag and `where` is written by hand.
    """
    name: str
    sql_type: str
    comment: str = ""
    maps: tuple | None = None
    where: str = ""
    flag: bool = False                     # BIT flag, default 0


@dataclass(frozen=True)
class Spec:
    file: str
    title: str
    labels_doc: str
    strategy: str | None = None            # None = any strategy
    rule_name: str | None = None           # pick this rule instead of "the rule of `strategy`"
    params: tuple = ()
    json_fields: tuple = ()                # (alias, json key, 'text' | 'float')
    select_extra: tuple = ()
    joins: tuple = ()
    score_abs: bool = False
    notes: str = ""


def num(name, source, key, op, comment=""):
    return P(name, "FLOAT", comment, maps=(source, key, op))


def txt(name, source, key, comment="", length=64):     # length kept for existing calls
    return P(name, "NVARCHAR(400)", comment, maps=(source, key, "in"))


def flag(name, where, on, comment=""):
    return P(name, "BIT", comment, maps=on, where=where, flag=True)


_PREV_CANDLE_JOIN = """LEFT JOIN indicator_values p                            -- candle right before the signal candle
       ON p.exchange   = s.exchange
      AND p.symbol     = s.symbol
      AND p.timeframe  = s.timeframe
      AND p.ts         = s.ts - @timeframe * 60"""

_MACD_FLAGS = (
    flag("fresh_hist_cross", "(@fresh_hist_cross = 0 OR (p.macd_hist <= 0 AND iv.macd_hist > 0))",
         ("flags", "fresh_hist_cross"),
         "1 = histogram went <=0 -> >0 versus the PREVIOUS candle"),
    flag("macd_below_zero", "(@macd_below_zero = 0 OR iv.macd < 0)",
         ("indicator", "macd", "lt"),
         "1 = MACD line < 0 (cross below the centerline)"),
    num("hist_min", "indicator", "macd_hist", "min", "e.g. 0 = histogram positive"),
)

SPECS = (
    Spec("Momentum_signals.sql", "MOMENTUM SIGNALS", strategy="momentum",
         labels_doc="Signal labels: STRONG_BUY | BUY.  Score is 0..1 (confidence / 100).",
         params=(
             txt("velocity_tier", "details", "momentum_velocity_tier",
                 "EXPLOSIVE_SURGE | AGGRESSIVE_ACCELERATION | SUSTAINED_STEADY_MOMENTUM | LATENT_DRIFT"),
             num("min_price_chg_1", "indicator", "price_change_1", "min", "percent, last candle"),
             num("min_volume_ratio", "details", "real_volume_ratio", "min", "volume / previous-20 average"),
             num("max_rsi", "indicator", "rsi_14", "max", "the strategy itself already enforces <= 63"),
             num("min_accel", "indicator", "momentum_acceleration", "min"),
             flag("macd_hist_pos", "(@macd_hist_pos = 0 OR iv.macd_hist > 0)",
                  ("indicator", "macd_hist", "gt"),
                  "1 = MACD histogram must be > 0"),
             num("min_rel_atr", "details", "relative_atr_14", "min", "e.g. 0.02 = volatility expanding"),
         ),
         json_fields=(("velocity_tier", "momentum_velocity_tier", "text"), ("route", "tactical_execution_route", "text"),
                      ("volume_ratio", "real_volume_ratio", "float"), ("rel_atr", "relative_atr_14", "float")),
         select_extra=("d.velocity_tier", "iv.price_change_1", "iv.price_change_2", "iv.momentum_acceleration",
                       "d.volume_ratio", "iv.rsi_14", "iv.macd_hist", "d.rel_atr", "d.route")),

    Spec("MACDAnalysis_signals.sql", "MACD ANALYSIS SIGNALS", strategy="macd_analysis",
         labels_doc="Signal labels: BULLISH_CROSSOVER | BEARISH_CROSSOVER | BULLISH_TERRITORY | BEARISH_TERRITORY | NEUTRAL",
         params=_MACD_FLAGS + (
             txt("confirmation", "details", "confirmation_level", "STRONG_CONFIRMATION | WEAK_CONFIRMATION | ..."),
             txt("hist_trend", "details", "histogram_trend", "STRENGTHENING | WEAKENING | STABLE", 16),
             num("min_volume_ratio", "details", "volume_ratio", "min"),
             num("max_rsi", "indicator", "rsi_14", "max"),
             num("min_price_chg_1", "indicator", "price_change_1", "min", "percent"),
         ),
         json_fields=(("confirmation", "confirmation_level", "text"), ("hist_trend", "histogram_trend", "text"),
                      ("volume_ratio", "volume_ratio", "float")),
         select_extra=("iv.macd", "iv.macd_signal", "iv.macd_hist", "p.macd_hist AS prev_macd_hist", "iv.rsi_14",
                       "iv.price_change_1", "d.volume_ratio", "d.confirmation", "d.hist_trend"),
         joins=(_PREV_CANDLE_JOIN,)),

    Spec("MACDCrossoverQuality_signals.sql", "MACD CROSSOVER QUALITY SIGNALS", strategy="macd_crossover_quality",
         labels_doc=("Signal labels: STRONG_VALIDATED_REVERSAL_BUY | STANDARD_TREND_CONTINUATION_BUY\n"
                     "     | HIGH_VELOCITY_TREND_REJECTION_EXIT (an exit signal; its score is positive)"),
         params=_MACD_FLAGS + (
             txt("crossover_type", "details", "crossover_type", "BULLISH_CROSSOVER | BEARISH_CROSSOVER"),
             num("min_quality", "details", "crossover_quality_score", "min", "0..100"),
             num("min_volume_ratio", "details", "real_volume_ratio", "min"),
             num("max_rsi", "indicator", "rsi_14", "max"),
             num("min_price_chg_1", "indicator", "price_change_1", "min", "percent"),
         ),
         json_fields=(("crossover_type", "crossover_type", "text"), ("quality", "crossover_quality_score", "float"),
                      ("cross_velocity", "angular_cross_velocity", "float"), ("volume_ratio", "real_volume_ratio", "float")),
         select_extra=("iv.macd", "iv.macd_signal", "iv.macd_hist", "p.macd_hist AS prev_macd_hist", "iv.rsi_14",
                       "iv.price_change_1", "d.crossover_type", "d.quality", "d.cross_velocity", "d.volume_ratio"),
         joins=(_PREV_CANDLE_JOIN,)),

    Spec("Bollinger_signals.sql", "BOLLINGER SIGNALS", strategy="bollinger",
         labels_doc=("Stored rows are actionable candles passing momentum, volume, and RSI filters.\n"
                     "   Filter on @signal_labels: TRIGGER_BUY_EXECUTION | TACTICAL_WATCH_LIST.\n"
                     "   Score is 0..1 (burst confidence / 100)."),
         params=(
             txt("burst_direction", "details", "burst_direction",
                 "BULLISH_BURST_ACTIVE | BULLISH_BURST_STARTING | UPTREND_STARTING | BEARISH_BURST_ACTIVE | STABLE_OR_RANGING", 40),
             txt("squeeze_class", "details", "squeeze_classification",
                 "EXTREME_SQUEEZE | TIGHT_SQUEEZE | NORMAL_RANGE | WIDE_EXPANDED", 40),
             num("min_momentum_1h", "details", "momentum_1h_pct", "min", "percent, last candle"),
             num("min_volume_ratio", "details", "volume_ratio", "min", "volume / previous-20 average"),
             num("max_rsi", "details", "rsi", "max"),
             num("max_bandwidth_pct", "details", "bandwidth_pct", "max", "Bollinger bandwidth %, small = tight"),
             num("max_bb_position", "details", "bb_position_pct", "max", "% inside the band (0 = lower band, 100 = upper)"),
         ),
         json_fields=(("burst_direction", "burst_direction", "text"), ("squeeze_class", "squeeze_classification", "text"),
                      ("momentum_1h", "momentum_1h_pct", "float"), ("volume_ratio", "volume_ratio", "float"),
                      ("rsi", "rsi", "float"), ("bandwidth_pct", "bandwidth_pct", "float"),
                      ("bb_position", "bb_position_pct", "float"), ("bw_velocity", "bandwidth_expansion_velocity", "float"),
                      ("slope_pct", "middle_band_slope_pct", "float")),
         select_extra=("d.burst_direction", "d.squeeze_class", "d.momentum_1h", "d.volume_ratio", "d.rsi",
                       "d.bandwidth_pct", "d.bb_position", "d.bw_velocity", "d.slope_pct")),

    Spec("BBSqueezeDuration_signals.sql", "BOLLINGER SQUEEZE DURATION", strategy="bb_squeeze_duration",
         labels_doc=("Signal labels: ACTIVE_SQUEEZE (squeeze >= 10 candles) | POST_SQUEEZE (up to 4 candles after exit).\n"
                     "   details.lifecycle_state is ACTIVE_SQUEEZE or POST_SQUEEZE_WINDOW. Score is 0..1."),
         params=(
             txt("lifecycle_state", "details", "lifecycle_state", "ACTIVE_SQUEEZE | POST_SQUEEZE_WINDOW", 40),
             num("min_squeeze_hours", "details", "squeeze_hours", "min", "how long the compression lasted"),
             num("max_min_bandwidth", "details", "min_bandwidth", "max", "tightest bandwidth reached during the squeeze"),
             num("min_momentum_1h", "details", "active_1h_momentum", "min", "percent"),
             num("min_volume_ratio", "details", "current_volume_ratio", "min"),
             num("max_rsi", "details", "current_rsi", "max"),
             flag("macd_hist_pos", "(@macd_hist_pos = 0 OR d.macd_hist > 0)",
                  ("details", "current_macd_hist", "gt"),
                  "1 = MACD histogram must be > 0"),
         ),
         json_fields=(("lifecycle_state", "lifecycle_state", "text"), ("squeeze_hours", "squeeze_hours", "float"),
                      ("min_bandwidth", "min_bandwidth", "float"), ("current_bandwidth", "current_bandwidth", "float"),
                      ("bandwidth_expansion", "bandwidth_expansion_rate", "float"),
                      ("bb_position", "current_bb_position", "float"), ("momentum_1h", "active_1h_momentum", "float"),
                      ("volume_ratio", "current_volume_ratio", "float"), ("rsi", "current_rsi", "float"),
                      ("macd_hist", "current_macd_hist", "float")),
         select_extra=("d.lifecycle_state", "d.squeeze_hours", "d.min_bandwidth", "d.current_bandwidth",
                       "d.bandwidth_expansion", "d.bb_position", "d.momentum_1h", "d.volume_ratio", "d.rsi", "d.macd_hist")),

    Spec("Divergence_signals.sql", "DIVERGENCE SIGNALS", strategy="divergence_detection", score_abs=True,
         labels_doc=("Signal labels: BUY (bullish divergence) | SELL (bearish divergence)\n"
                     "   The detailed label lives in details.tactical_action:\n"
                     "     STRONG_BUY_REVERSAL | BUY_TREND_CONTINUATION | STRONG_SHORT_REVERSAL\n"
                     "     | TACTICAL_LONGS_WATCH | TACTICAL_SHORTS_WATCH\n"
                     "   Score is SIGNED: negative for bearish divergences. @min_score and sort-by-score use ABS(score)."),
         params=(
             txt("divergence_type", "details", "divergence", "REGULAR_BULLISH | HIDDEN_BULLISH | REGULAR_BEARISH | HIDDEN_BEARISH", 40),
             txt("tactical_action", "details", "tactical_action", "e.g. STRONG_BUY_REVERSAL", 40),
             txt("verification", "details", "verification_source", "oscillator that confirmed it: RSI | MACD | BOTH", 16),
             num("min_confidence", "details", "confidence_score", "min", "0..100"),
             num("min_pivot_hours", "details", "pivot_distance_hours", "min", "skip same-bar noise"),
             num("max_pivot_hours", "details", "pivot_distance_hours", "max", "how far back the matched pivot is"),
             num("min_volume_ratio", "details", "volume_ratio", "min"),
         ),
         json_fields=(("divergence_type", "divergence", "text"), ("tactical_action", "tactical_action", "text"),
                      ("verification", "verification_source", "text"), ("confidence", "confidence_score", "float"),
                      ("pivot_hours", "pivot_distance_hours", "float"), ("pivot_price", "pivot_price", "float"),
                      ("volume_ratio", "volume_ratio", "float"), ("rsi", "rsi", "float"), ("macd_hist", "macd_hist", "float")),
         select_extra=("d.divergence_type", "d.tactical_action", "d.verification", "d.confidence", "d.pivot_hours",
                       "d.pivot_price", "d.volume_ratio", "d.rsi", "d.macd_hist")),

    Spec("HighGainScanner_signals.sql", "HIGH-GAIN SCANNER", strategy="high_gain_scanner",
         labels_doc=("Signal labels (exact strings, they contain spaces and brackets):\n"
                     "     URGENT_MARKET_BUY (HIGH_GAIN_BREAKOUT) | STRATEGIC_LIMIT_ENTRY (ACCELERATING_MOMENTUM)\n"
                     "     | PLACEMENT_ALERT_WATCH (COILING_ENERGY)\n"
                     "   Score is 0..1 (explosive potential / 100)."),
         params=(
             txt("volatility_posture", "details", "volatility_posture",
                 "FRESH_COMPRESSION_BREAKOUT | ACTIVE_COMPRESSION | STANDARD_VOLATILITY_EXPANSION", 40),
             num("min_momentum_1h", "details", "momentum_1h_pct", "min", "percent"),
             num("min_accel", "details", "acceleration_vector", "min"),
             num("min_volume_ratio", "details", "volume_ratio", "min"),
             num("max_rsi", "details", "rsi", "max"),
             num("max_bandwidth_pct", "details", "bandwidth_pct", "max"),
             flag("macd_hist_pos", "(@macd_hist_pos = 0 OR d.macd_hist > 0)",
                  ("details", "macd_hist", "gt"),
                  "1 = MACD histogram must be > 0"),
         ),
         json_fields=(("volatility_posture", "volatility_posture", "text"), ("momentum_1h", "momentum_1h_pct", "float"),
                      ("momentum_2h", "momentum_2h_pct", "float"), ("momentum_3h", "momentum_3h_pct", "float"),
                      ("volume_ratio", "volume_ratio", "float"), ("accel", "acceleration_vector", "float"),
                      ("bandwidth_pct", "bandwidth_pct", "float"), ("bb_position", "bb_position", "float"),
                      ("rsi", "rsi", "float"), ("macd_hist", "macd_hist", "float"),
                      ("take_profit", "take_profit", "text"), ("stop_loss", "stop_loss", "text")),
         select_extra=("d.volatility_posture", "d.momentum_1h", "d.momentum_2h", "d.momentum_3h", "d.volume_ratio",
                       "d.accel", "d.bandwidth_pct", "d.bb_position", "d.rsi", "d.macd_hist", "d.take_profit", "d.stop_loss")),

    Spec("MasterAggregator_signals.sql", "MASTER SIGNAL AGGREGATOR", strategy="master_signal_aggregator",
         labels_doc=("Signal labels: STRONG_CONVERGENCE_BUY | VALIDATED_MASTER_BUY | LATENT_WATCH_TARGET\n"
                     "   score = master_score / 150 (capped at 1).  Raw points (details.master_score): 40 watch, 70 validated,\n"
                     "   110 strong convergence.  Each module's evidence counts for 6 hours with decay; details.subsystem_scores\n"
                     "   are the decayed contributions and details.evidence_age_hours says how old each one is.\n"
                     "   hours_ago = age of the FRESHEST evidence (0 = a module fires on this very candle)."),
         params=(
             num("min_master_score", "details", "master_score", "min", "raw points: 40 watch, 70 validated, 110 strong"),
             num("min_active_count", "details", "active_indicators_count", "min", "how many modules agree (0..5)"),
             num("max_hours_ago", "details", "hours_ago", "max", "0 = only when a module fires on this candle"),
             num("min_sub_momentum", "details", "subsystem_scores.momentum", "min"),
             num("min_sub_bollinger", "details", "subsystem_scores.bollinger", "min"),
             num("min_sub_macd", "details", "subsystem_scores.macd", "min"),
             num("min_sub_oversold", "details", "subsystem_scores.oversold", "min"),
             num("min_sub_divergence", "details", "subsystem_scores.divergence", "min"),
             num("min_volume_ratio", "details", "volume_ratio", "min"),
             num("max_rsi", "details", "rsi", "max"),
         ),
         json_fields=(("master_score", "master_score", "float"), ("active_count", "active_indicators_count", "float"),
                      ("hours_ago", "hours_ago", "float"),
                      ("sub_momentum", "subsystem_scores.momentum", "float"), ("sub_bollinger", "subsystem_scores.bollinger", "float"),
                      ("sub_macd", "subsystem_scores.macd", "float"), ("sub_oversold", "subsystem_scores.oversold", "float"),
                      ("sub_divergence", "subsystem_scores.divergence", "float"),
                      ("volume_ratio", "volume_ratio", "float"), ("rsi", "rsi", "float")),
         select_extra=("d.master_score", "d.active_count", "d.hours_ago", "d.sub_momentum", "d.sub_bollinger",
                       "d.sub_macd", "d.sub_oversold", "d.sub_divergence", "d.volume_ratio", "d.rsi")),

    Spec("Oversold_signals.sql", "OVERSOLD SIGNALS", strategy="oversold",
         labels_doc=("Signal label: BUY only.  Score is in (0, 1] reflecting RSI depth, volume, ADX, and bounce.\n"
                     "   Defaults filter on RSI, volume ratio, and ADX; set @max_rsi to e.g. 30 for deep oversold only."),
         params=(
             num("max_rsi", "indicator", "rsi_14", "max", "e.g. 30 = deeply oversold only"),
             num("min_adx", "details", "adx", "min", "trend strength"),
             num("min_volume_ratio", "details", "volume_ratio", "min"),
             flag("hist_turning_up", "(@hist_turning_up = 0 OR d.macd_hist > d.prev_hist)",
                  ("flags", "hist_turning_up"),
                  "1 = MACD histogram rose versus the previous candle"),
             num("min_price_chg_1", "details", "price_change_1", "min", "percent (positive = bounce started)"),
         ),
         json_fields=(("macd_hist", "macd_hist", "float"), ("prev_hist", "previous_macd_hist", "float"),
                      ("price_change_1", "price_change_1", "float"), ("volume_ratio", "volume_ratio", "float"),
                      ("adx", "adx", "float"), ("ema_50", "ema_50", "float")),
         select_extra=("iv.rsi_14", "d.macd_hist", "d.prev_hist", "d.price_change_1", "d.volume_ratio", "d.adx", "d.ema_50")),

    Spec("AnyStrategy_signals.sql", "ANY STRATEGY / COMPOSITE SIGNALS", strategy=None, rule_name="composite_strong_buy",
         labels_doc=("Use this for composite strategies from configs/strategies.yaml and for a mixed feed across strategies.\n"
                     "   Composite labels: STRONG_BUY | BUY | SELL | STRONG_SELL   (score is -1..+1).\n"
                     "   Set @exclude_strategies = NULL to include built-in strategies too."),
         params=(), json_fields=(), select_extra=()),
)


def _sql_str(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _literal(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return repr(float(value)) if isinstance(value, float) else str(value)
    return _sql_str(str(value))


def _pad(text: str, width: int = 54) -> str:
    return text.ljust(width)


def _rule_for(spec: Spec, rules: list[AlertRule]) -> AlertRule | None:
    for rule in rules:
        if spec.rule_name:
            if rule.name == spec.rule_name:
                return rule
        elif spec.strategy in rule.strategies:
            return rule
    return None


def _json_alias(spec: Spec, key: str) -> str | None:
    return next((alias for alias, k, _ in spec.json_fields if k == key), None)


def _param_condition(p: P, spec: Spec) -> str:
    source, key, op = p.maps
    column = f"d.{_json_alias(spec, key)}" if source == "details" else f"iv.{key}"
    if op == "in":
        return (f"(@{p.name} IS NULL OR {column} IN "
                f"(SELECT LTRIM(RTRIM(value)) FROM STRING_SPLIT(@{p.name}, ',')))")
    return f"(@{p.name} IS NULL OR {column} {_SQL_OPS[op]} @{p.name})"


def _rule_defaults(spec: Spec, rule: AlertRule | None) -> dict[str, object]:
    """Map each parameter to its default value taken from the alert rule's conditions."""
    defaults: dict[str, object] = {}
    if rule is None:
        return defaults
    by_map = {p.maps: p for p in spec.params if p.maps}

    def bind(target: tuple, value) -> None:
        param = by_map.get(target)
        if param is None:          # fail loudly, or the query and notifier silently differ
            raise ValueError(f"alert rule {rule.name!r}: {target} has no parameter in {spec.file}")
        defaults[param.name] = 1 if param.flag else value

    for source, conditions in (("details", rule.details), ("indicator", rule.indicators)):
        for key, cond in conditions.items():
            if (source, key, "in") in by_map:                       # text parameter
                values = cond.one_of or ((cond.eq,) if cond.eq is not None else ())
                if values:
                    bind((source, key, "in"), ",".join(map(str, values)))
                    continue
            if cond.eq is not None or cond.one_of:
                bind((source, key, "eq"), cond.eq)
            for op in ("min", "max", "gt", "lt"):
                value = getattr(cond, op)
                if value is None:
                    continue
                if op in ("gt", "lt") and value != 0:
                    raise ValueError(f"alert rule {rule.name!r}: {key}: only '{op}: 0' is supported")
                bind((source, key, op), value)
    for name in rule.flags:
        bind(("flags", name), 1)
    return defaults


def render(spec: Spec, rules: list[AlertRule], default_query: dict | None = None) -> str:
    rule = _rule_for(spec, rules)
    query = rule.query if rule else (default_query or {})

    def q(name: str, fallback=None) -> str:
        return _literal(query.get(name, fallback))

    defaults = _rule_defaults(spec, rule)
    use_abs = spec.score_abs or bool(rule and rule.abs_score)
    sc = "ABS(s.score)" if use_abs else "s.score"
    version = None if spec.strategy is None else getattr(BUILTIN_STRATEGIES[spec.strategy], "version", None)
    any_strategy = spec.strategy is None
    L: list[str] = []
    A = L.append

    A("-- GENERATED from configs/alert_rules.yaml: do not edit by hand.")
    A("-- Change the rule in the YAML, then run:  python -m signal_engine.cli sql-queries\n")
    A("/* =====================================================================")
    A(f"   {spec.title}" + ("" if any_strategy else f"  (strategy = '{spec.strategy}')"))
    A(f"   {spec.labels_doc}")
    A(f"   Defaults = alert rule {rule.name!r}: running as-is shows what the notifier would pick." if rule
      else "   No alert rule exists for this strategy, so every default below is NULL (= no filter).")
    A("   Every filter is optional: set it to NULL to switch it off.  ts = candle OPEN time (UTC epoch seconds).")
    A("   To see only what is fresh right now, set @max_age_candles = 2.")
    A("   ===================================================================== */\n")

    A("-- ---------- scope ----------")
    A(_pad(f"DECLARE @exchange         NVARCHAR(32)  = {q('exchange', 'nobitex')};"))
    A(_pad(f"DECLARE @timeframe        INT           = {q('timeframe', 60)};") + " -- minutes")
    if any_strategy:
        included = ",".join(rule.strategies) if rule and rule.strategies else None
        A(_pad(f"DECLARE @strategies       NVARCHAR(400) = {_literal(included)};") + " -- CSV of strategy names, NULL = all")
        excluded = ",".join(rule.exclude_strategies) if rule and rule.exclude_strategies else None
        A(_pad(f"DECLARE @exclude_strategies NVARCHAR(400) = {_literal(excluded)};") + " -- CSV of strategies to leave out")
    else:
        A(_pad(f"DECLARE @strategy         NVARCHAR(64)  = '{spec.strategy}';"))
    A(_pad(f"DECLARE @strategy_version NVARCHAR(16)  = {_literal(rule.version if rule else None)};")
      + (f" -- NULL = all versions (current code version: {_literal(version)})" if version else " -- NULL = all versions"))
    A("")
    A("-- ---------- signal filters ----------")
    A(_pad(f"DECLARE @symbol           NVARCHAR(32)  = {q('symbol')};") + " -- e.g. 'BTCIRT'")
    labels = ",".join(rule.signals) if rule and rule.signals else None
    A(_pad(f"DECLARE @signal_labels    NVARCHAR(400) = {_literal(labels)};") + " -- CSV of labels, NULL = all")
    min_score = rule.min_score if rule else None
    A(_pad(f"DECLARE @min_score        FLOAT         = {_literal(min_score)};")
      + (" -- compared as ABS(score)" if use_abs else ""))
    A(_pad(f"DECLARE @from_ts          BIGINT        = {q('from_ts')};") + " -- epoch seconds (candle open)")
    A(f"DECLARE @to_ts            BIGINT        = {q('to_ts')};")
    A(_pad(f"DECLARE @max_age_candles  INT           = {q('max_age_candles')};") + " -- 1 = only the newest candle, 2 = last two ...")
    A("")
    if spec.params:
        A("-- ---------- strategy-specific filters ----------")
        for p in spec.params:
            default = _literal(defaults.get(p.name, 0 if p.flag else None))
            A(_pad(f"DECLARE @{p.name.ljust(16)} {p.sql_type.ljust(13)} = {default};") + (f" -- {p.comment}" if p.comment else ""))
        A("")
    A("-- ---------- notification helper ----------")
    A(_pad(f"DECLARE @only_unsent      BIT           = {q('only_unsent', 0)};") + " -- 1 = skip signals already sent on @channel")
    A(f"DECLARE @channel          NVARCHAR(16)  = {q('channel', 'telegram')};\n")
    A("-- ---------- sorting / paging ----------")
    A(_pad(f"DECLARE @sort_by          NVARCHAR(20)  = {q('sort_by', 'time')};") + " -- 'time' | 'score' | 'symbol'")
    A(_pad(f"DECLARE @sort_dir         NVARCHAR(4)   = {q('sort_dir', 'DESC')};") + " -- 'ASC' | 'DESC'")
    A(f"DECLARE @limit            INT           = {q('limit', 100)};")
    A(f"DECLARE @offset           INT           = {q('offset', 0)};\n")
    A("-- newest candle we have for this exchange/timeframe (signals are sparse, so use indicator_values)")
    A("DECLARE @latest_ts BIGINT =")
    A("    (SELECT MAX(ts) FROM indicator_values WHERE exchange = @exchange AND timeframe = @timeframe);")
    A("DECLARE @age_ts BIGINT =")
    A("    CASE WHEN @max_age_candles IS NULL THEN NULL")
    A("         ELSE @latest_ts - (@max_age_candles - 1) * @timeframe * 60 END;\n")

    A("SELECT")
    A("    s.symbol,")
    if any_strategy:
        A("    s.strategy,")
    A("    s.strategy_version,")
    A("    s.signal,")
    A("    s.score,")
    A("    DATEADD(second, s.ts, '1970-01-01') AS candle_open_utc,")
    A("    DATEADD(second, s.ts + @timeframe * 60, '1970-01-01') AS candle_close_utc,")
    A("    iv.[close],")
    for col in spec.select_extra:
        A(f"    {col},")
    A("    s.details")
    A("FROM signals s")
    A("LEFT JOIN indicator_values iv")
    A("       ON iv.exchange  = s.exchange")
    A("      AND iv.symbol    = s.symbol")
    A("      AND iv.timeframe = s.timeframe")
    A("      AND iv.ts        = s.ts")
    for join in spec.joins:
        A(join)
    A("LEFT JOIN notifications_sent n")
    A("       ON n.exchange         = s.exchange")
    A("      AND n.symbol           = s.symbol")
    A("      AND n.timeframe        = s.timeframe")
    A("      AND n.ts               = s.ts")
    A("      AND n.strategy         = s.strategy")
    A("      AND n.strategy_version = s.strategy_version")
    A("      AND n.channel          = @channel")
    if spec.json_fields:
        A("CROSS APPLY (")
        A("    SELECT")
        parts = []
        for alias, key, kind in spec.json_fields:
            raw = f"CASE WHEN ISJSON(s.details) = 1 THEN JSON_VALUE(s.details, '$.{key}') END"
            parts.append(f"        {raw if kind == 'text' else f'TRY_CAST({raw} AS FLOAT)'} AS {alias}")
        A(",\n".join(parts))
        A(") d")
    A("WHERE s.exchange  = @exchange")
    A("  AND s.timeframe = @timeframe")
    if any_strategy:
        A("  AND (@strategies IS NULL OR s.strategy IN (SELECT LTRIM(RTRIM(value)) FROM STRING_SPLIT(@strategies, ',')))")
        A("  AND (@exclude_strategies IS NULL OR s.strategy NOT IN (SELECT LTRIM(RTRIM(value)) FROM STRING_SPLIT(@exclude_strategies, ',')))")
    else:
        A("  AND s.strategy  = @strategy")
    A("  AND (@strategy_version IS NULL OR s.strategy_version = @strategy_version)")
    A("  AND (@symbol           IS NULL OR s.symbol = @symbol)")
    A("  AND (@signal_labels    IS NULL OR s.signal IN (SELECT LTRIM(RTRIM(value)) FROM STRING_SPLIT(@signal_labels, ',')))")
    A(f"  AND (@min_score        IS NULL OR {sc} >= @min_score)")
    A("  AND (@from_ts          IS NULL OR s.ts >= @from_ts)")
    A("  AND (@to_ts            IS NULL OR s.ts <= @to_ts)")
    A("  AND (@age_ts           IS NULL OR s.ts >= @age_ts)")
    for p in spec.params:
        A(f"  AND {p.where if p.where else _param_condition(p, spec)}")
    A("  AND (@only_unsent      = 0     OR n.ts IS NULL)")
    A("ORDER BY")
    A("    CASE WHEN @sort_by = 'time'   AND @sort_dir = 'DESC' THEN s.ts     END DESC,")
    A("    CASE WHEN @sort_by = 'time'   AND @sort_dir = 'ASC'  THEN s.ts     END ASC,")
    A(f"    CASE WHEN @sort_by = 'score'  AND @sort_dir = 'DESC' THEN {sc} END DESC,")
    A(f"    CASE WHEN @sort_by = 'score'  AND @sort_dir = 'ASC'  THEN {sc} END ASC,")
    A("    CASE WHEN @sort_by = 'symbol' AND @sort_dir = 'DESC' THEN s.symbol END DESC,")
    A("    CASE WHEN @sort_by = 'symbol' AND @sort_dir = 'ASC'  THEN s.symbol END ASC,")
    A(f"    s.ts DESC, {sc} DESC, s.symbol                  -- stable tiebreaker")
    A("OFFSET @offset ROWS FETCH NEXT @limit ROWS ONLY;")
    return "\n".join(line.rstrip() for line in L) + "\n"


def load_rules(path: Path | None = None) -> list[AlertRule]:
    path = Path(path or get_settings().alert_rules_path)
    return parse_rules(yaml.safe_load(path.read_text(encoding="utf-8")) or {}, get_settings().notify_max_age_candles)


def render_all(rules: list[AlertRule] | None = None) -> dict[str, str]:
    rules = load_rules() if rules is None else rules
    cfg = yaml.safe_load(Path(get_settings().alert_rules_path).read_text(encoding="utf-8")) or {}
    default_query = parse_query("defaults", (cfg.get("defaults") or {}).get("query"))
    return {spec.file: render(spec, rules, default_query) for spec in SPECS}


def write_all(out_dir: Path | None = None) -> list[Path]:
    out_dir = Path(out_dir or OUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, text in render_all().items():
        path = out_dir / name
        path.write_text(text, encoding="utf-8", newline="\n")
        written.append(path)
    return written