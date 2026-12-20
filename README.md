# CryptoSignalEngine

A hourly pipeline for spot crypto markets on **Nobitex**. It downloads closed candles, computes 59 technical indicators per candle, runs a set of independent trading strategies over those indicators, stores every signal they emit, and pushes the strongest ones to **Telegram** and/or **email** according to a rule file. It can also watch positions you have actually bought (take-profit, stop-loss, trailing stop, sell signals, RSI/MACD warnings) and replay stored signals against stored candles in a realistic backtester.

> **Not financial advice.** The engine produces signals and alerts. It never places orders. A stored signal is not evidence of profitability; use the backtester and look at *edge vs baseline* on out-of-sample data before trusting any strategy.

The design rule everything else follows: **strategies are pure functions of an `indicator_values` DataFrame.** They never touch the database or the network. Services read the data, call the strategy, and persist the result. That is what makes strategies testable, backtestable, and safe to run incrementally.

---

## Table of contents

1. [Requirements](#1-requirements)
2. [Repository layout](#2-repository-layout)
3. [Quick start](#3-quick-start)
4. [Configuration](#4-configuration)
   - [4.1 `.env` settings](#41-env-settings)
   - [4.2 `configs/symbols.yaml`](#42-configssymbolsyaml)
   - [4.3 `configs/strategies.yaml`](#43-configsstrategiesyaml)
   - [4.4 `configs/alert_rules.yaml`](#44-configsalert_rulesyaml)
5. [Database schema](#5-database-schema)
6. [Pipeline overview](#6-pipeline-overview)
7. [Stage 1 – Ingest](#7-stage-1--ingest)
8. [Stage 2 – Compute indicators](#8-stage-2--compute-indicators)
9. [Stage 3 – Evaluate strategies](#9-stage-3--evaluate-strategies)
10. [Stage 4 – Notify](#10-stage-4--notify)
11. [Generated SQL query files and the `alerts` preview](#11-generated-sql-query-files-and-the-alerts-preview)
12. [Stage 5 – Position watcher](#12-stage-5--position-watcher)
13. [Scheduler](#13-scheduler)
14. [Backtest](#14-backtest)
15. [CLI reference](#15-cli-reference)
16. [Tests](#16-tests)
17. [Extending the engine](#17-extending-the-engine)
18. [Troubleshooting](#18-troubleshooting)
19. [Gotchas and invariants](#19-gotchas-and-invariants)

---

## 1. Requirements

- **Python 3.10 or newer** (`pyproject.toml` says `>=3.10`; the suite was last run on 3.12).
- **SQL Server** with the **Microsoft ODBC Driver for SQL Server** (the sample `.env` uses Driver 17; Driver 18 also works as long as the driver name in `DATABASE_URL` matches what is installed). `pyodbc` is a hard dependency.
- Internet access to `apiv2.nobitex.ir` (and `api.telegram.org` / `smtp.gmail.com` if alerts are on). Nobitex sits behind ArvanCloud, which can block some IPs or locations (see [Troubleshooting](#18-troubleshooting)).
- Python dependencies (installed by `pip install -e .`): `pandas`, `numpy`, `pandas-ta`, `requests`, `SQLAlchemy>=2.0`, `pyodbc`, `APScheduler>=3.10,<4`, `pydantic-settings>=2.0`, `PyYAML`. Dev extras: `pytest`, `ruff`.

Other databases: SQLAlchemy Core is used for all engine reads and writes, and `.env.example` shows a PostgreSQL URL. PostgreSQL would additionally need `psycopg` installed (it is not a declared dependency) and the tables created with `metadata.create_all` rather than the T-SQL scripts. The generated query files in `sql/queries/` are T-SQL only. SQLite is used by the tests.

---
