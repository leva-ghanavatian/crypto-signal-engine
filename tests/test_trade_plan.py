import math

import pytest

from signal_engine.domain.trade_plan import (DEFAULT_FEE_RATE, break_even_price, plan_trade,
                                              target_price_for_net_profit)
from signal_engine.reporting import format_trade_plan


def test_without_fees_matches_the_old_calculator():
    p = plan_trade(105452, 5.1, 3, 3, fee_rate=0.0)       # old output: 108615.56 / 102288.44 / 16134.16
    assert round(p.take_profit_price, 2) == 108615.56
    assert round(p.stop_loss_price, 2) == 102288.44
    assert round(p.gross_profit, 2) == round(p.gross_loss, 2) == 16134.16
    assert p.net_profit == pytest.approx(p.gross_profit)
    assert p.risk_reward_net == pytest.approx(p.risk_reward_gross) == pytest.approx(1.0)


def test_fees_shrink_profit_and_grow_loss():
    p = plan_trade(105452, 5.1, 3, 3, fee_rate=0.0035)
    assert p.net_profit < p.gross_profit
    assert p.net_loss > p.gross_loss
    assert p.risk_reward_net < p.risk_reward_gross        # a "1:1" trade is really worse than 1:1


def test_break_even_covers_both_fees():
    fee, entry, qty = 0.0035, 105452, 5.1
    be = break_even_price(entry, fee)
    net = be * qty * (1 - fee) - entry * qty * (1 + fee)
    assert net == pytest.approx(0, abs=1e-6)
    assert be > entry


def test_target_price_for_net_profit_hits_the_requested_net():
    fee, entry, qty, pct = 0.0035, 105452, 5.1, 3
    price = target_price_for_net_profit(entry, pct, fee)
    cost = entry * qty * (1 + fee)
    net = price * qty * (1 - fee) - cost
    assert net == pytest.approx(cost * pct / 100)


def test_tiny_prices_are_not_rounded_away():
    p = plan_trade(0.000123, 2_000_000, 5, 3, fee_rate=0.002)      # old code rounded to 2 decimals -> 0.0
    assert p.take_profit_price == pytest.approx(0.00012915)
    assert plan_trade(0.000123, 1, 5, 3, price_decimals=6).take_profit_price == 0.000129
    assert "0.000129" in format_trade_plan(p)


@pytest.mark.parametrize("kwargs", [
    dict(entry_price=0, quantity=1, take_profit_pct=3, stop_loss_pct=3),
    dict(entry_price=1, quantity=-1, take_profit_pct=3, stop_loss_pct=3),
    dict(entry_price=1, quantity=1, take_profit_pct=0, stop_loss_pct=3),
    dict(entry_price=1, quantity=1, take_profit_pct=3, stop_loss_pct=100),
    dict(entry_price=1, quantity=1, take_profit_pct=3, stop_loss_pct=3, fee_rate=1.0),
])
def test_invalid_inputs_raise(kwargs):
    with pytest.raises(ValueError):
        plan_trade(**kwargs)


def test_default_fee_is_conservative_and_report_renders():
    assert 0 < DEFAULT_FEE_RATE < 0.01
    text = format_trade_plan(plan_trade(105452, 5.1, 3, 3))
    assert "NET profit" in text and "net of fees" in text and not math.isnan(len(text))