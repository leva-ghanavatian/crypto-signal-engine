from datetime import datetime

import pytest

from signal_engine.pipeline.scheduler import build_trigger


def next_fire(trigger, hour, minute):
    now = datetime(2026, 11, 27, hour, minute, tzinfo=trigger.timezone)
    return trigger.get_next_fire_time(None, now)


def test_hourly_fires_two_minutes_after_each_tehran_hour():
    t = build_trigger(60, 2, "Asia/Tehran")
    fire = next_fire(t, 10, 5)
    assert (fire.hour, fire.minute) == (11, 2)
    fire = next_fire(t, 10, 1)
    assert (fire.hour, fire.minute) == (10, 2)


def test_sub_hourly_timeframes_fire_every_candle():
    t = build_trigger(15, 2, "Asia/Tehran")
    assert [next_fire(t, 10, m).minute for m in (0, 5, 20, 40, 50)] == [2, 17, 32, 47, 2]


@pytest.mark.parametrize("timeframe, offset", [(45, 2), (0, 0), (120, 2), (60, 60), (60, -1)])
def test_unsupported_settings_are_rejected(timeframe, offset):
    with pytest.raises(ValueError):
        build_trigger(timeframe, offset, "Asia/Tehran")