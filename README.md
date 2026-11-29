# from repo root
python -m venv .venv
source .venv/bin/activate         # macOS/Linux
# .venv\Scripts\activate          # Windows (cmd)
# .venv\Scripts\Activate.ps1      # Windows (PowerShell)




Later, beyond the original scope
Alerting: pushing signals somewhere like Telegram.
API or dashboard.
More exchanges or timeframes. The structure allows it, but nothing is written.
Parallel fetching, once you've measured how long a real ingestion run takes.

pytest -q                                   # expect 50 passed
signal-engine plan --entry 105452 --qty 5.1 --tp 3 --sl 3 --fee 0.002
signal-engine run                           # ingest -> compute -> evaluate once
signal-engine schedule                      # runs now, then 2 min after every Tehran hour