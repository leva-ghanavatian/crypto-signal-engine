# Crypto Signal Engine

Collects hourly candles from Nobitex, computes technical indicators, turns them into
BUY / SELL signals with a transparent scoring strategy, and can replay those signals on history
(with fees and slippage) to check whether they are worth anything.

```
Nobitex API ──ingest──▶ raw_candles ──compute──▶ indicator_values ──evaluate──▶ signals
                                                                                   │
                                                              backtest ◀───────────┘
```

| Stage | Reads | Writes | What it does |
|-------|-------|--------|--------------|
| `ingest` | Nobitex API | `raw_candles` | Fetches only the candles that are missing. Never stores a candle that is still forming. |
| `compute` | `raw_candles` | `indicator_values` | 59 indicators (pandas-ta) with fixed column names, plus the raw OHLCV on the same row. |
| `evaluate` | `indicator_values` | `signals` | Weighted average of signed rules, one score from -1 (bearish) to +1 (bullish) per candle. |
| `backtest` | candles + `signals` | report / CSV | Replays signals with fees and slippage and compares them with a no-skill baseline. |

Every stage is idempotent and incremental: running it twice never duplicates rows, and a missed
hour is recovered on the next run.

## Requirements

- Python 3.12 (the version the test suite was run on)
- SQL Server with the *ODBC Driver 17 for SQL Server* (or PostgreSQL: add `psycopg[binary]` and change `DATABASE_URL`)
- Internet access to `apiv2.nobitex.ir`

## Setup (Windows PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy .env.example .env          # then edit DATABASE_URL
```

Create the tables by running the scripts in `sql/schema/` in order (`001` to `004`) against your database.
They are safe to re-run.

## Configuration

| File | Purpose |
|------|---------|
| `.env` | Database URL and settings (never committed) |
| `configs/symbols.yaml` | Coins to track. Load with `signal-engine seed-symbols` |
| `configs/strategies.yaml` | Strategy weights and score thresholds |

Settings that can go in `.env` (defaults in `src/signal_engine/config/settings.py`):

| Variable | Default | Meaning |
|----------|---------|---------|
| `DATABASE_URL` | required | SQLAlchemy URL |
| `TIMEFRAME` | `60` | Candle size in minutes (the scheduler supports values that divide 60) |
| `TIMEZONE` | `Asia/Tehran` | Exchange clock: VWAP day reset and scheduling |
| `SCHEDULE_OFFSET_MINUTES` | `2` | Wait after a candle closes before fetching |
| `FETCH_LOOKBACK_CANDLES` | `300` | History fetched the first time a symbol is seen |
| `INDICATOR_WARMUP_CANDLES` | `300` | History re-read so EMA / RSI / ATR are accurate |
| `TRADING_FEE_RATE` | `0.0035` | Fee per side used by backtests. **Set your own tier.** |
| `MAX_RETRIES`, `RETRY_BACKOFF_SECONDS`, `REQUEST_TIMEOUT` | `3`, `2.0`, `30` | Exchange request behaviour |
| `LOG_LEVEL` | `INFO` | Logs go to the console and `logs/signal_engine.log` |

## Usage

```powershell
signal-engine seed-symbols       # load configs/symbols.yaml into the database
signal-engine run                # ingest -> compute -> evaluate, once
signal-engine schedule           # run now, then 2 minutes after every Tehran hour
signal-engine backtest --split 0.7
signal-engine plan --entry 105452 --qty 5.1 --tp 3 --sl 3 --fee 0.002
```

Single stages: `signal-engine ingest`, `compute`, `evaluate`. The pipeline commands (`run`, `ingest`,
`compute`, `evaluate`) exit with a non-zero code if any symbol failed, so Task Scheduler or a monitor
can notice.

`schedule` is a long-running process. On Windows, run it in a terminal, or let Task Scheduler call
`signal-engine run` every hour instead.

### Reading signals

```sql
SELECT TOP 20 symbol, DATEADD(SECOND, CAST(ts AS INT), '19700101') AS ts_utc, signal, score, details
FROM dbo.signals
WHERE strategy = 'composite'
ORDER BY ts DESC, score DESC;
```

`details` holds the score of each rule as JSON, so you can see why a signal fired.

### Backtesting

```powershell
signal-engine backtest --split 0.7                          # defaults: TP 3%, SL 3%, hold up to 24 candles
signal-engine backtest --exit-on none --csv trades.csv      # ignore SELL signals; save every trade
```

How the simulator stays honest: a signal is acted on at the **next** candle's open; if a stop and a
target are touched in the same candle the **stop** wins; gaps fill at the real open; fees are charged
on both sides plus slippage; one position per symbol; long-only.

Read the result like this:

1. Look at **EDGE vs BASELINE**. The baseline enters on every candle with the same exits and costs.
   A strategy only has skill if it beats it clearly (|t| > 2).
2. Use `--split` to tune on the first part of the history and judge on the rest. Every parameter you
   try is another chance to fit noise.
3. t-statistics assume independent trades. Crypto trades are correlated, so real significance is lower.

## Project layout

```
src/signal_engine/
  config/       settings, logging, symbol seeding
  domain/       models, indicator column list, trade-plan maths (pure, no I/O)
  exchanges/    ExchangeClient interface + Nobitex implementation
  ingestion/    candles -> raw_candles
  indicators/   raw_candles -> indicator_values
  strategies/   signed rules, composite strategy, registry
  pipeline/     compute / evaluate services, runner, scheduler
  backtest/     simulator and statistics
  storage/      engine, table definitions, repositories
  cli.py        the `signal-engine` command
sql/schema/     table definitions (SQL Server)
configs/        symbols and strategies
tests/
```

## Extending

- **New rule or strategy:** add a function to `strategies/rules.py` and register it in `RULES`, then
  give it a weight in `configs/strategies.yaml`. Rules return a Series in [-1, +1]; NaN means "cannot
  evaluate yet". Bump `version` when you change a strategy so old and new signals stay comparable.
- **New exchange:** implement `ExchangeClient.fetch_candles` in `exchanges/` and construct it in
  `pipeline/runner.py`. Every table is already keyed by exchange.
- **New indicator:** add it in `indicators/engine.py` and to `domain/indicator_columns.py`, add the column
  to `sql/schema/003_indicator_values.sql` (and `ALTER TABLE` your existing table), then re-run `compute`.

## Tests

```powershell
pytest -q
ruff check src tests --select F,E9
```

## Caveats

- The thresholds and weights are starting points carried over from the original engine, not
  calibrated values. Use the backtester on real history before trusting any signal.
- Fees depend on your Nobitex volume tier; the default is the conservative end of the range.
- Nothing here is financial advice.