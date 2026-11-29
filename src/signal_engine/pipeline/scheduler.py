import logging

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from signal_engine.config.settings import get_settings
from signal_engine.pipeline.runner import build_runner

logger = logging.getLogger(__name__)


def build_trigger(timeframe: int, offset_minutes: int, tz: str) -> CronTrigger:
    """Fire `offset_minutes` after every candle close.

    Nobitex candles open on Tehran clock boundaries (verified for 60 min: open times fall at :30 UTC),
    so the trigger runs in Asia/Tehran. Only timeframes that divide an hour are supported.
    """
    if timeframe <= 0 or 60 % timeframe != 0:
        raise ValueError(f"unsupported timeframe {timeframe}: must divide 60 minutes")
    if not 0 <= offset_minutes < timeframe:
        raise ValueError(f"schedule offset must be in [0, {timeframe})")
    minutes = ",".join(str(m + offset_minutes) for m in range(0, 60, timeframe))
    return CronTrigger(minute=minutes, timezone=tz)


def run_scheduler(run_immediately: bool = True) -> None:
    settings = get_settings()
    runner = build_runner()
    scheduler = BlockingScheduler(timezone=settings.timezone)
    scheduler.add_job(
        runner.run,
        build_trigger(settings.timeframe, settings.schedule_offset_minutes, settings.timezone),
        id="pipeline", coalesce=True, max_instances=1, misfire_grace_time=300,
    )
    logger.info("scheduler started (%s, every %d min, +%d min after close). Ctrl+C to stop.",
                settings.timezone, settings.timeframe, settings.schedule_offset_minutes)
    if run_immediately:
        runner.run()                       # catch up right away; later runs are incremental
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("scheduler stopped")