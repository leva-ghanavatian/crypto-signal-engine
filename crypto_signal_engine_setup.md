# Crypto Signal Engine — Database Setup and Pipeline Runbook

## Purpose

This document explains how to set up the Crypto Signal Engine project with a new SQL Server database and execute its main processing pipeline.

It documents the steps we performed, from creating the database to generating and inspecting trading signals.

The original environment was:

- Operating system: Windows
- Terminal: PowerShell
- Database: Microsoft SQL Server
- Database management: SQL Server Management Studio (SSMS)
- Python environment: `.venv`
- Exchange: Nobitex
- Project database: `CryptoSignalEngine`

The commands can be adapted for another server or machine.

---

# 1. Prerequisites

Make sure the following are installed:

- Python
- SQL Server
- SQL Server Management Studio (SSMS)
- Microsoft ODBC Driver 17 for SQL Server
- Project dependencies

Open PowerShell and navigate to the project directory:

```powershell
cd C:\02_master\languages\python\crypto-signal-engine
```

Activate the virtual environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

The terminal should show:

```text
(.venv)
```

If setting up a completely new machine, create the virtual environment and install the project dependencies according to the repository's installation instructions.

---

# 2. Create the SQL Server Database

First, create an empty database manually.

1. Open SQL Server Management Studio.
2. Connect to your SQL Server instance.
3. In Object Explorer, right-click **Databases**.
4. Select **New Database**.
5. Enter:

```text
CryptoSignalEngine
```

6. Click OK.

**Important:** Creating the database and creating its tables are two separate operations.

We create the database in SSMS and initialize its tables using Python in the next steps.

---

# 3. Configure the .env File

Create a `.env` file in the project root.

The configuration used in our original setup was:

```env
DATABASE_URL=mssql+pyodbc:///?odbc_connect=DRIVER%3D%7BODBC+Driver+17+for+SQL+Server%7D%3BSERVER%3Dlocalhost%3BDATABASE%3DCryptoSignalEngine%3BTrusted_Connection%3Dyes
TIMEFRAME=60
TIMEZONE=Asia/Tehran
SCHEDULE_OFFSET_MINUTES=2
FETCH_LOOKBACK_CANDLES=300
INDICATOR_WARMUP_CANDLES=300
TRADING_FEE_RATE=0.0035
MAX_RETRIES=3
RETRY_BACKOFF_SECONDS=2.0
REQUEST_TIMEOUT=30
LOG_LEVEL=INFO
```

### Understanding the database connection

The important part is:

```text
SERVER=localhost;
DATABASE=CryptoSignalEngine;
Trusted_Connection=yes
```

- `SERVER=localhost`: SQL Server is running on the same machine.
- `DATABASE=CryptoSignalEngine`: The database we created.
- `Trusted_Connection=yes`: Uses Windows authentication.
- `DRIVER={ODBC Driver 17 for SQL Server}`: Specifies the installed ODBC driver.

If you use another server, update the server and database names accordingly.

The connection string is URL-encoded intentionally.

The timezone in our original configuration was `Asia/Tehran`. Change it if the new deployment should use another timezone.

---

# 4. Test the Database Connection

Before initializing anything, verify that Python can connect to SQL Server.

Run:

```powershell
python -c "from signal_engine.storage.database import check_connection; check_connection(); print('Connected to CryptoSignalEngine successfully')"
```

Expected output:

```text
Connected to CryptoSignalEngine successfully
```

If the connection fails, check:

- Is SQL Server running?
- Does the database exist?
- Is the database name correct in `.env`?
- Is the ODBC driver installed?
- Does your Windows account have database access?
- Is the `.env` file in the project root?

Do not continue until the connection works.

---

# 5. Initialize the Database Tables

At this point, we have an empty SQL Server database.

Now we need to create the tables required by the Python application.

Run:

```powershell
python -c "from signal_engine.storage.tables import metadata; from signal_engine.storage.database import get_engine; metadata.create_all(get_engine()); print('Tables initialized successfully')"
```

Expected output:

```text
Tables initialized successfully
```

### What does this command do?

- `metadata`: Contains the SQLAlchemy table definitions.
- `get_engine()`: Returns the database engine.
- `metadata.create_all()`: Creates the tables defined in the metadata if they do not already exist.

### Verify the tables

Run:

```powershell
python -c "from sqlalchemy import inspect; from signal_engine.storage.database import get_engine; print(inspect(get_engine()).get_table_names())"
```

Our output was:

```text
['indicator_values', 'raw_candles', 'signals', 'symbols']
```

### The four main tables

| Table | Purpose |
|---|---|
| `symbols` | Stores configured exchange symbols |
| `raw_candles` | Stores raw OHLCV market data |
| `indicator_values` | Stores calculated technical indicators |
| `signals` | Stores strategy evaluation results |

**Important:** `metadata.create_all()` creates missing tables. It does not create the SQL Server database itself, and it does not clear existing data.

---

# 6. Seed the Symbols Table

The project maintains its exchange symbols in:

```text
configs/symbols.yaml
```

This file contains three groups:

- `active`
- `caution`
- `inactive`

The seeding code reads these groups and inserts or updates their records in the database.

Run:

```powershell
python -m signal_engine.cli seed-symbols
```

Our original output was:

```text
seeded 289 symbols
```

### Important: Seeding uses upserts

Seeding does not automatically delete symbols that are no longer present in the YAML file.

It inserts new symbols and updates existing ones.

For example, if a symbol was previously active but is removed from the YAML file, it may remain in the database.

### Optional: Completely refresh the Nobitex symbols

If you want the database symbols to exactly reflect the current YAML configuration, you can delete the existing Nobitex records first.

In SSMS, execute:

```sql
USE CryptoSignalEngine;

DELETE FROM symbols
WHERE exchange = 'nobitex';
```

Then return to PowerShell:

```powershell
python -m signal_engine.cli seed-symbols
```

This removes only Nobitex records from the `symbols` table.

It does not delete candles, indicators, or signals.

**Warning:** Make sure you are connected to the correct database before executing DELETE.

### Verify the active symbols

Run:

```powershell
python -c "from signal_engine.storage.symbol_repository import SymbolRepository; from signal_engine.storage.database import get_engine; r=SymbolRepository(get_engine()); print('Active:', len(r.get_active('nobitex'))); print('ACTIRT present:', any(s == 'ACTIRT' for s in r.get_active('nobitex')))"
```

Our output after updating the YAML was:

```text
Active: 195
ACTIRT present: False
```

The exact number depends on the contents of `symbols.yaml`.

---

# 7. Ingest Market Candles

Now that the symbols are seeded, we can fetch their historical market data.

Run:

```powershell
python -m signal_engine.cli ingest
```

This stage:

1. Reads active symbols from the database.
2. Fetches candle data from Nobitex.
3. Processes the returned market data.
4. Saves the candles in `raw_candles`.

Our original output:

```text
ingestion done: 192 ok, 3 failed, 32966 new candles
```

### Understanding the result

- 192 symbols were processed successfully.
- 3 symbols failed.
- 32,966 new candles were stored.

The failed symbols were:

```text
DAIIRT
USDCIRT
USDTIRT
```

They returned HTTP 403.

### Investigating the HTTP 403 errors

We tested the Nobitex history endpoint directly.

The diagnostic code was:

```powershell
@'
import requests

url = "https://apiv2.nobitex.ir/market/udf/history"
params = {
    "resolution": "60",
    "from": 1795063083,
    "to": 1796143083,
}

for symbol in ["BTCIRT", "DAIIRT", "USDCIRT", "USDTIRT"]:
    params["symbol"] = symbol
    r = requests.get(url, params=params, timeout=30)
    print(f"\n{symbol}: HTTP {r.status_code}")
    print(r.text[:500])
'@ | python -
```

The results were:

| Symbol | HTTP status |
|---|---:|
| BTCIRT | 200 |
| DAIIRT | 403 |
| USDCIRT | 403 |
| USDTIRT | 403 |

We inspected the response and found:

```text
Server: ArvanCloud

Error 403 | Access Denied

The request has been blocked from your IP or your location!

Error Code: 403
Server Code: 2027
Domain: apiv2.nobitex.ir
```

This indicated an IP/location security restriction imposed by ArvanCloud.

It was not a SQL Server problem.

It was also different from the earlier ACTIRT HTTP 400 error, which explicitly returned:

```json
{
    "status": "failed",
    "code": "InvalidSymbol",
    "message": "The symbol \"ACTIRT\" is not a valid market pair."
}
```

**Important:** Do not automatically remove a symbol just because its API request returns HTTP 403. First inspect the response to understand the actual cause.

---

# 8. Compute Technical Indicators

After ingesting candles, the next stage calculates technical indicators.

The correct CLI command is:

```powershell
python -m signal_engine.cli compute
```

Do not use:

```powershell
python -m signal_engine.cli indicators
```

The CLI does not have an `indicators` command.

### What happens in this stage?

1. Reads stored candles from `raw_candles`.
2. Calculates the configured technical indicators.
3. Saves the calculated values in `indicator_values`.

Our output:

```text
indicators done: 195 ok, 0 failed, 55690 new rows
```

This means:

- 195 symbols processed successfully.
- No symbol failed.
- 55,690 new indicator rows were generated.

### A warning we encountered

During computation, Pandas printed:

```text
RuntimeWarning: divide by zero encountered in log10
```

This means a calculation attempted to compute the base-10 logarithm of zero.

The result can be negative infinity (`-inf`).

The computation completed successfully, but this warning should be investigated later to make sure invalid values do not affect strategy evaluation.

---

# 9. Evaluate Strategies and Generate Signals

Now we can evaluate the calculated indicators against the configured strategies.

Run:

```powershell
python -m signal_engine.cli evaluate
```

This stage:

1. Reads calculated indicator values.
2. Evaluates the configured strategy logic.
3. Generates trading signals.
4. Stores the results in the `signals` table.

Our output:

```text
signals done: 195 ok, 0 failed, 52156 new signals
```

Results:

- 195 symbols processed.
- Zero failures.
- 52,156 new signal records generated.

---

# 10. Inspect the Generated Signals in SSMS

At this point, we have generated signals and stored them in SQL Server.

Open SSMS and execute:

```sql
USE CryptoSignalEngine;

SELECT TOP 10 *
FROM signals
ORDER BY id DESC;
```

The query returned 52,156 rows in total in our original run.

The result included these columns:

| Column | Description |
|---|---|
| `exchange` | Exchange name |
| `symbol` | Market symbol |
| `timeframe` | Candle timeframe |
| `ts` | Timestamp |
| `strategy` | Strategy name |
| `strategy_version` | Strategy version |
| `signal` | Generated signal |
| `score` | Strategy score |
| `details` | Additional indicator-related information |

We observed signal values such as:

```text
BUY
SELL
NEUTRAL
```

The `details` column contained indicator-related data.

This confirms that the strategy evaluation results were successfully stored in the database.

It does not mean that trades were executed or that the signals are profitable.

---

# 11. Complete Command Sequence

For a fresh database, the complete process is:

1. Create the SQL Server database.
2. Configure `.env`.
3. Test the database connection.
4. Initialize the database tables.
5. Seed the symbols.
6. Ingest candles.
7. Compute indicators.
8. Evaluate strategies.
9. Inspect the results.

Here are all the main PowerShell commands together.

```powershell
# 1. Test the database connection

python -c "from signal_engine.storage.database import check_connection; check_connection(); print('Connected to CryptoSignalEngine successfully')"


# 2. Initialize the database tables

python -c "from signal_engine.storage.tables import metadata; from signal_engine.storage.database import get_engine; metadata.create_all(get_engine()); print('Tables initialized successfully')"


# 3. Verify the tables

python -c "from sqlalchemy import inspect; from signal_engine.storage.database import get_engine; print(inspect(get_engine()).get_table_names())"


# 4. Seed symbols

python -m signal_engine.cli seed-symbols


# 5. Ingest market candles

python -m signal_engine.cli ingest


# 6. Compute technical indicators

python -m signal_engine.cli compute


# 7. Evaluate strategies

python -m signal_engine.cli evaluate
```

Then inspect the signals in SSMS:

```sql
USE CryptoSignalEngine;

SELECT TOP 10 *
FROM signals
ORDER BY id DESC;
```

---

# 12. Other Available CLI Commands

When we inspected the CLI help, the available commands were:

```text
seed-symbols
ingest
compute
evaluate
run
schedule
plan
backtest
```

To inspect the current CLI commands on another machine:

```powershell
python -m signal_engine.cli --help
```

This guide documents the individual database initialization, ingestion, computation, and evaluation stages.

The behavior and configuration of `run`, `schedule`, `plan`, and `backtest` are not covered here.

---

# 13. Results from Our Original Run

These are the actual results we obtained on December 1, 2026.

| Stage | Result |
|---|---:|
| Symbols seeded | 289 |
| Active Nobitex symbols | 195 |
| Candle ingestion successful | 192 |
| Candle ingestion failed | 3 |
| New candles | 32,966 |
| Indicator computation successful | 195 |
| Indicator computation failed | 0 |
| New indicator rows | 55,690 |
| Signal evaluation successful | 195 |
| Signal evaluation failed | 0 |
| New signal rows | 52,156 |

---

# 14. Final Notes

- Always verify the database connection before initializing tables.
- The SQL Server database must be created manually before running `metadata.create_all()`.
- Seeding uses upserts and does not automatically remove stale symbols.
- Use the optional DELETE procedure only when you intentionally want to rebuild the symbols table.
- Run the pipeline stages in order: seed, ingest, compute, evaluate.
- Always inspect warnings and errors, even when a stage reports success.
- HTTP 403 errors may be caused by IP/location restrictions rather than invalid symbols.
- The `log10` warnings during indicator computation should be investigated.
- Keep `.env` machine-specific.
- Never commit credentials or sensitive connection information to a public repository.

**End of runbook.**