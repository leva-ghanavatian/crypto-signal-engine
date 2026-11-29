"""Pure backtest maths: replay signals on candles. No I/O.

Realism rules (each one closes a classic source of fake profits):
  * a signal is known only when its candle CLOSES -> the trade is entered at the NEXT candle's open;
  * if a stop and a target are both touched inside one candle, the STOP is assumed to hit first;
  * a gap through the stop fills at the (worse) open, a gap through the target at the (better) open;
  * fees are charged on both sides and slippage on every market-type fill;
  * one open position per symbol, and no trade is built across missing candles.
Long-only: spot markets cannot be shorted, so SELL signals only close positions.
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd

from signal_engine.domain.trade_plan import DEFAULT_FEE_RATE

TRADE_COLUMNS = ["symbol", "signal", "score", "signal_ts", "entry_ts", "entry_price", "exit_ts",
                 "exit_price", "exit_reason", "candles_held", "gross_return", "net_return"]


@dataclass(frozen=True)
class BacktestParams:
    timeframe: int = 60                               # minutes
    take_profit_pct: float = 3.0
    stop_loss_pct: float = 3.0
    max_hold_candles: int = 24
    fee_rate: float = DEFAULT_FEE_RATE                # per side
    slippage_bps: float = 5.0                         # per market-type fill
    entry_signals: tuple[str, ...] = ("BUY", "STRONG_BUY")
    exit_signals: tuple[str, ...] = ("SELL", "STRONG_SELL")   # () disables signal exits

    def __post_init__(self) -> None:
        if self.take_profit_pct <= 0 or not 0 < self.stop_loss_pct < 100:
            raise ValueError("take_profit_pct must be > 0 and stop_loss_pct in (0, 100)")
        if self.max_hold_candles < 1 or self.timeframe < 1:
            raise ValueError("max_hold_candles and timeframe must be >= 1")
        if not 0 <= self.fee_rate < 1 or self.slippage_bps < 0:
            raise ValueError("fee_rate must be in [0, 1) and slippage_bps >= 0")


def simulate(symbol: str, candles: pd.DataFrame, signals: pd.DataFrame, params: BacktestParams,
             baseline: bool = False) -> pd.DataFrame:
    """candles: ts, open, high, low, close (ascending). signals: ts, signal, score.

    baseline=True ignores the signals and enters whenever flat: the 'no skill' benchmark that
    uses exactly the same exits, fees and slippage.
    """
    c = candles.sort_values("ts").reset_index(drop=True)
    n = len(c)
    if n < 2:
        return pd.DataFrame(columns=TRADE_COLUMNS)

    ts = c["ts"].to_numpy(dtype="int64")
    o, h, l, cl = (c[k].to_numpy(dtype="float64") for k in ("open", "high", "low", "close"))
    tf = params.timeframe * 60
    label_by_ts = dict(zip(signals["ts"].tolist(), signals["signal"].tolist()))
    score_by_ts = dict(zip(signals["ts"].tolist(), signals["score"].tolist()))
    labels = [label_by_ts.get(t) for t in ts.tolist()]
    entry_set, exit_set = set(params.entry_signals), set(params.exit_signals)
    slip, fee = params.slippage_bps / 10_000.0, params.fee_rate

    def find_exit(e: int, entry_fill: float) -> tuple[int, float, str, bool]:
        """-> (exit candle index, raw exit price, reason, is_market_order)"""
        tp = entry_fill * (1 + params.take_profit_pct / 100)
        sl = entry_fill * (1 - params.stop_loss_pct / 100)
        last = min(n - 1, e + params.max_hold_candles - 1)
        for j in range(e, last + 1):
            if j > e:
                if ts[j] - ts[j - 1] != tf:                       # missing candles: path unknown
                    return j - 1, cl[j - 1], "data_gap", True
                if o[j] <= sl:
                    return j, o[j], "stop_loss", True             # gapped through the stop
                if o[j] >= tp:
                    return j, o[j], "take_profit", False          # gapped through the target
            if l[j] <= sl:                                        # stop checked BEFORE target
                return j, sl, "stop_loss", True
            if h[j] >= tp:
                return j, tp, "take_profit", False
            if exit_set and j < last and labels[j] in exit_set and ts[j + 1] - ts[j] == tf:
                return j + 1, o[j + 1], "signal_exit", True       # signal known at close -> next open
        if last == e + params.max_hold_candles - 1:
            return last, cl[last], "time_stop", True
        return last, cl[last], "end_of_data", True

    rows = []
    i = 0
    while i < n - 1:
        wants_entry = True if baseline else labels[i] in entry_set
        if not wants_entry or ts[i + 1] - ts[i] != tf:
            i += 1
            continue
        e = i + 1                                                 # enter at the NEXT candle's open
        entry_fill = o[e] * (1 + slip)
        x, raw_exit, reason, is_market = find_exit(e, entry_fill)
        exit_fill = raw_exit * (1 - slip) if is_market else raw_exit
        rows.append({
            "symbol": symbol, "signal": "ANY" if baseline else labels[i],
            "score": np.nan if baseline else score_by_ts.get(int(ts[i]), np.nan),
            "signal_ts": int(ts[i]), "entry_ts": int(ts[e]), "entry_price": entry_fill,
            "exit_ts": int(ts[x]), "exit_price": exit_fill, "exit_reason": reason,
            "candles_held": x - e + 1,
            "gross_return": exit_fill / entry_fill - 1.0,         # price move incl. slippage, before fees
            "net_return": exit_fill * (1 - fee) / (entry_fill * (1 + fee)) - 1.0,
        })
        i = x                                                     # flat again: the exit candle may signal anew
    return pd.DataFrame(rows, columns=TRADE_COLUMNS)


def summarize(trades: pd.DataFrame) -> dict:
    """Statistics of net per-trade returns (fractions: 0.01 = 1%)."""
    n = len(trades)
    if n == 0:
        return {"trades": 0}
    r = trades["net_return"].to_numpy(dtype="float64")
    wins, losses = r[r > 0], r[r < 0]
    std = float(r.std(ddof=1)) if n > 1 else float("nan")
    se = std / np.sqrt(n) if n > 1 else float("nan")
    mean = float(r.mean())
    equity = np.cumsum(r[np.argsort(trades["exit_ts"].to_numpy(), kind="stable")])
    peak = np.maximum.accumulate(np.maximum(equity, 0.0))
    return {
        "trades": n,
        "win_rate": float((r > 0).mean()),
        "mean_return": mean,
        "median_return": float(np.median(r)),
        "std": std,
        "se": se,
        "t_stat": mean / se if se and se > 0 else float("nan"),
        "ci95": (mean - 1.96 * se, mean + 1.96 * se) if n > 1 else (float("nan"), float("nan")),
        "profit_factor": float(wins.sum() / -losses.sum()) if losses.size else float("inf"),
        "avg_win": float(wins.mean()) if wins.size else 0.0,
        "avg_loss": float(losses.mean()) if losses.size else 0.0,
        "max_drawdown": float((peak - equity).max()),       # running sum of per-trade returns, peak to trough
        "avg_candles_held": float(trades["candles_held"].mean()),
    }


def breakdown(trades: pd.DataFrame, by: str) -> pd.DataFrame:
    """Trades, win rate and mean net return per value of a column (exit_reason, signal, symbol)."""
    if trades.empty:
        return pd.DataFrame(columns=["trades", "win_rate", "mean_return"])
    g = trades.groupby(by)["net_return"]
    return pd.DataFrame({"trades": g.size(), "win_rate": g.apply(lambda s: (s > 0).mean()),
                         "mean_return": g.mean()}).sort_values("trades", ascending=False)


def edge_vs_baseline(strategy: dict, baseline: dict) -> dict:
    """Difference in mean net return and its Welch t-statistic."""
    if strategy.get("trades", 0) < 2 or baseline.get("trades", 0) < 2:
        return {"edge": float("nan"), "t_stat": float("nan")}
    edge = strategy["mean_return"] - baseline["mean_return"]
    se = np.sqrt(strategy["se"] ** 2 + baseline["se"] ** 2)
    return {"edge": edge, "t_stat": edge / se if se > 0 else float("nan")}