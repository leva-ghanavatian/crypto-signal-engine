from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # storage
    database_url: str

    # exchange
    nobitex_base_url: str = "https://apiv2.nobitex.ir"
    timeframe: int = "60"              # minutes, as the Nobitex UDF API expects
    request_timeout: int = 30
    max_retries: int = 3
    retry_backoff_seconds: float = 2.0

    # pipeline
    fetch_lookback_candles: int = 300  # enough warm-up for EMA50 / Ichimoku 52
    indicator_warmup_candles: int = 300   # history re-read before new rows (EMA/RSI/ATR convergence)
    timezone: str = "Asia/Tehran"

    # logging
    log_level: str = "INFO"
    log_dir: Path = PROJECT_ROOT / "logs"


@lru_cache
def get_settings() -> Settings:
    return Settings()