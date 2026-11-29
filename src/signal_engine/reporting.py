"""Human-readable output. Kept out of the domain so the maths stays pure."""
import math

from signal_engine.domain.trade_plan import TradePlan


def _money(x: float) -> str:
    """Thousands separators, and enough decimals for tiny prices (SHIB, PEPE...) to stay visible."""
    if x == 0:
        return "0.00"
    decimals = max(2, 5 - math.floor(math.log10(abs(x))))
    return f"{x:,.{decimals}f}"


def format_trade_plan(p: TradePlan, currency: str = "Toman") -> str:
    line = "=" * 54
    return "\n".join([
        line, "TRADE PLAN", line,
        "ENTRY",
        f"   Entry price:        {_money(p.entry_price)} {currency}",
        f"   Quantity:           {p.quantity:,.8g}",
        f"   Invested:           {_money(p.invested)} {currency}",
        f"   Fee per side:       {p.fee_rate:.2%}",
        f"   Break-even price:   {_money(p.break_even_price)} {currency}",
        "",
        f"TAKE PROFIT  (+{p.take_profit_pct:g}% price move)",
        f"   Price:              {_money(p.take_profit_price)} {currency}",
        f"   Gross profit:       +{_money(p.gross_profit)} {currency}",
        f"   NET profit:         +{_money(p.net_profit)} {currency}",
        "",
        f"STOP LOSS  (-{p.stop_loss_pct:g}% price move)",
        f"   Price:              {_money(p.stop_loss_price)} {currency}",
        f"   Gross loss:         -{_money(p.gross_loss)} {currency}",
        f"   NET loss:           -{_money(p.net_loss)} {currency}",
        "",
        f"RISK/REWARD   gross {p.risk_reward_gross:.2f}:1   |   net of fees {p.risk_reward_net:.2f}:1",
        line,
    ])
    
def _pct(x: float, digits: int = 2, signed: bool = False) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    return f"{x * 100:+.{digits}f}%" if signed else f"{x * 100:.{digits}f}%"


def _num(x: float, digits: int = 2) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{digits}f}"


def _stats_table(title_a: str, a: dict, title_b: str, b: dict) -> list[str]:
    def row(label, key, fmt):
        va = fmt(a[key]) if a.get("trades") else "-"
        vb = fmt(b[key]) if b.get("trades") else "-"
        return f"   {label:<26}{va:>14}{vb:>14}"
    return [
        f"   {'':<26}{title_a:>14}{title_b:>14}",
        f"   {'Trades':<26}{a.get('trades', 0):>14}{b.get('trades', 0):>14}",
        row("Win rate", "win_rate", _pct),
        row("Mean net return/trade", "mean_return", lambda v: _pct(v, 3, True)),
        row("Median net return", "median_return", lambda v: _pct(v, 3, True)),
        row("Profit factor", "profit_factor", _num),
        row("Avg win", "avg_win", lambda v: _pct(v, 2, True)),
        row("Avg loss", "avg_loss", lambda v: _pct(v, 2, True)),
        row("Max drawdown (sum)", "max_drawdown", _pct),
        row("Avg candles held", "avg_candles_held", lambda v: _num(v, 1)),
    ]


def format_backtest(r, tz: str = "Asia/Tehran") -> str:
    """r: BacktestResult. Neutral reporting: numbers first, then caveats - no trading advice."""
    import pandas as pd
    from signal_engine.backtest.engine import breakdown

    line = "=" * 62
    p = r.params
    out = [line, f"BACKTEST  {r.strategy} v{r.version}   |   {r.symbols_tested} symbols", line]
    if r.period:
        d = lambda t: pd.Timestamp(t, unit="s", tz="UTC").tz_convert(tz).strftime("%Y-%m-%d")
        out.append(f"Period: {d(r.period[0])} -> {d(r.period[1])} ({tz})")
    out += [f"Exits: TP +{p.take_profit_pct:g}% | SL -{p.stop_loss_pct:g}% | max hold {p.max_hold_candles} candles"
            f" | signal exit on {','.join(p.exit_signals) or 'none'}",
            f"Costs: fee {p.fee_rate:.2%}/side | slippage {p.slippage_bps:g} bps | entries on {','.join(p.entry_signals)}",
            "Entries at the NEXT candle's open; stop assumed first if stop and target share a candle.", ""]

    out += _stats_table("STRATEGY", r.summary, "BASELINE", r.baseline_summary)
    if r.summary.get("trades", 0) > 1:
        lo, hi = r.summary["ci95"]
        out.append(f"   95% CI of strategy mean: {_pct(lo, 3, True)} .. {_pct(hi, 3, True)}")
    e = r.edge
    out += ["", f"EDGE vs BASELINE (same exits and costs, entering on every candle): "
                f"{_pct(e['edge'], 3, True)}  (t = {_num(e['t_stat'])})"]

    if not r.trades.empty:
        out += ["", "BY EXIT REASON"]
        for name, row in breakdown(r.trades, "exit_reason").iterrows():
            out.append(f"   {name:<14}{int(row['trades']):>7} trades   win {_pct(row['win_rate'], 0):>5}   mean {_pct(row['mean_return'], 3, True)}")
        out += ["", "BY SIGNAL"]
        for name, row in breakdown(r.trades, "signal").iterrows():
            out.append(f"   {name:<14}{int(row['trades']):>7} trades   win {_pct(row['win_rate'], 0):>5}   mean {_pct(row['mean_return'], 3, True)}")

    if r.parts:
        out += ["", f"SPLIT at {pd.Timestamp(r.split_ts, unit='s', tz='UTC').tz_convert(tz).strftime('%Y-%m-%d')}"
                    " (by entry time; tune on in-sample, judge on out-of-sample)"]
        for key, label in (("in_sample", "in-sample"), ("out_of_sample", "out-of-sample")):
            part = r.parts[key]
            out.append(f"   {label:<14}{part['strategy'].get('trades', 0):>6} trades   mean "
                       f"{_pct(part['strategy'].get('mean_return', float('nan')), 3, True):>9}   "
                       f"edge {_pct(part['edge']['edge'], 3, True):>9} (t = {_num(part['edge']['t_stat'])})")

    notes = []
    n = r.summary.get("trades", 0)
    if n < 30:
        notes.append("Fewer than 30 trades: too few to conclude anything.")
    if not math.isnan(e["t_stat"]) and abs(e["t_stat"]) < 2:
        notes.append("The edge is not statistically distinguishable from zero (|t| < 2).")
    if r.parts:
        a, b = r.parts["in_sample"]["edge"]["edge"], r.parts["out_of_sample"]["edge"]["edge"]
        if not (math.isnan(a) or math.isnan(b)) and a > 0 >= b:
            notes.append("Positive in-sample edge disappears out-of-sample: a classic sign of overfitting.")
    notes.append("Max drawdown is the peak-to-trough of the running SUM of per-trade returns across all "
                 "symbols; it is not a portfolio equity curve.")
    notes.append("t-statistics assume independent trades; crypto trades are correlated, so real "
                 "significance is lower than shown.")
    out += ["", "NOTES"] + [f"   - {t}" for t in notes] + [line]
    return "\n".join(out)    