"""Pure trade maths: targets, stop loss, fees. No I/O, no printing."""
from dataclasses import dataclass

DEFAULT_FEE_RATE = 0.0035   # 0.35% per side: conservative end of Nobitex's volume tiers. Set YOUR tier.


@dataclass(frozen=True)
class TradePlan:
    entry_price: float
    quantity: float
    fee_rate: float                 # per side (buy and sell), fraction of trade value
    take_profit_pct: float          # price move, before fees
    stop_loss_pct: float            # price move, before fees
    invested: float                 # entry_price * quantity (fees excluded)
    take_profit_price: float
    stop_loss_price: float
    break_even_price: float         # sell price at which fees are exactly covered
    gross_profit: float             # what the old calculator reported (no fees)
    gross_loss: float
    net_profit: float               # after the buy fee and the sell fee
    net_loss: float
    risk_reward_gross: float
    risk_reward_net: float


def _validate(entry_price: float, quantity: float, take_profit_pct: float,
              stop_loss_pct: float, fee_rate: float) -> None:
    if entry_price <= 0 or quantity <= 0:
        raise ValueError("entry_price and quantity must be positive")
    if take_profit_pct <= 0 or not 0 < stop_loss_pct < 100:
        raise ValueError("take_profit_pct must be > 0 and stop_loss_pct must be in (0, 100)")
    if not 0 <= fee_rate < 1:
        raise ValueError("fee_rate must be a fraction in [0, 1)")


def break_even_price(entry_price: float, fee_rate: float) -> float:
    """Price you must sell at to recover the buy fee and the sell fee."""
    return entry_price * (1 + fee_rate) / (1 - fee_rate)


def target_price_for_net_profit(entry_price: float, net_profit_pct: float, fee_rate: float) -> float:
    """Sell price that nets `net_profit_pct` of your total cash outlay after BOTH fees."""
    return break_even_price(entry_price, fee_rate) * (1 + net_profit_pct / 100)


def plan_trade(entry_price: float, quantity: float, take_profit_pct: float, stop_loss_pct: float,
               fee_rate: float = DEFAULT_FEE_RATE, price_decimals: int | None = None) -> TradePlan:
    """price_decimals: round the returned PRICES to the exchange tick (money amounts are never rounded)."""
    _validate(entry_price, quantity, take_profit_pct, stop_loss_pct, fee_rate)

    def price(x: float) -> float:
        return x if price_decimals is None else round(x, price_decimals)

    invested = entry_price * quantity
    cost = invested * (1 + fee_rate)                       # cash actually spent, buy fee included
    tp_price = entry_price * (1 + take_profit_pct / 100)
    sl_price = entry_price * (1 - stop_loss_pct / 100)
    net_profit = tp_price * quantity * (1 - fee_rate) - cost
    net_loss = cost - sl_price * quantity * (1 - fee_rate)
    gross_profit = invested * take_profit_pct / 100
    gross_loss = invested * stop_loss_pct / 100

    return TradePlan(
        entry_price=entry_price, quantity=quantity, fee_rate=fee_rate,
        take_profit_pct=take_profit_pct, stop_loss_pct=stop_loss_pct, invested=invested,
        take_profit_price=price(tp_price), stop_loss_price=price(sl_price),
        break_even_price=price(break_even_price(entry_price, fee_rate)),
        gross_profit=gross_profit, gross_loss=gross_loss,
        net_profit=net_profit, net_loss=net_loss,
        risk_reward_gross=take_profit_pct / stop_loss_pct,
        risk_reward_net=net_profit / net_loss if net_loss > 0 else float("inf"),
    )
    
def net_pnl(entry_price: float, quantity: float, price: float, fee_rate: float) -> tuple[float, float]:
    """Profit/loss if you sold everything at `price`, after BOTH fees.

    Returns (amount, fraction of your total cash outlay), e.g. (12_500.0, 0.021) = +2.1%.
    """
    cost = entry_price * quantity * (1 + fee_rate)
    proceeds = price * quantity * (1 - fee_rate)
    return proceeds - cost, (proceeds - cost) / cost    