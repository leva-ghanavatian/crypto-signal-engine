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
