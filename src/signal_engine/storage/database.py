from functools import lru_cache

from sqlalchemy import Engine, create_engine, text

from signal_engine.config.settings import get_settings


@lru_cache
def get_engine() -> Engine:
    url = get_settings().database_url
    options: dict = {"pool_pre_ping": True}      # drop dead connections automatically
    if url.startswith("mssql+pyodbc"):
        options["fast_executemany"] = True       # much faster bulk inserts on SQL Server
    return create_engine(url, **options)


def check_connection() -> None:
    """Raise if the database is unreachable."""
    with get_engine().connect() as conn:
        conn.execute(text("SELECT 1"))