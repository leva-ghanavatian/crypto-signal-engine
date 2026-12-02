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
