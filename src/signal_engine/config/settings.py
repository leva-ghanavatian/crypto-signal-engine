from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict
from signal_engine.domain.trade_plan import DEFAULT_FEE_RATE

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
    timeframe: int = 60              # minutes, as the Nobitex UDF API expects
    request_timeout: int = 30
    max_retries: int = 3
    retry_backoff_seconds: float = 2.0

    # pipeline
    fetch_lookback_candles: int = 300  # enough warm-up for EMA50 / Ichimoku 52
    indicator_warmup_candles: int = 300   # history re-read before new rows (EMA/RSI/ATR convergence)
    timezone: str = "Asia/Tehran"
    schedule_offset_minutes: int = 2   # wait this long after a candle closes before fetching
    trading_fee_rate: float = DEFAULT_FEE_RATE

    # logging
    log_level: str = "INFO"
    log_dir: Path = PROJECT_ROOT / "logs"
    
    # telegram alerts
    alert_rules_path: Path = PROJECT_ROOT / "configs" / "alert_rules.yaml"
    telegram_enabled: bool = False
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_proxy: str = ""
    notify_signals: str = ("STRONG_BUY,VALIDATED_MASTER_BUY,STRONG_VALIDATED_REVERSAL_BUY,"
                           "STRONG_CONVERGENCE_BUY,STRONG_BUY_REVERSAL")   # labels that count as "very good buy"
    notify_min_score: float = 0.5
    notify_strategies: str = ""        # comma list; empty = all strategies
    notify_max_age_candles: int = 2    # never alert on signals older than this (stops history spam)
    notify_tp_pct: float = 3.0
    notify_sl_pct: float = 3.0
    
    # position watcher
    watch_enabled: bool = True
    watch_digest_every_candles: int = 1          # status message every N candles (1 = every hour on 60m)
    watch_exit_signals: str = "SELL,STRONG_SELL"
    watch_rsi_overbought: float = 70.0
    watch_near_tp_fraction: float = 0.8
    
    # email alerts (Gmail)
    email_enabled: bool = False
    gmail_user: str = ""
    gmail_app_password: str = ""
    email_to: str = ""
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 465


@lru_cache
def get_settings() -> Settings:
    return Settings()