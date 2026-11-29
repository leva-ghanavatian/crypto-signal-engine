import numpy as np
import pandas as pd
import pytest

from signal_engine.domain.indicator_columns import INDICATOR_COLUMNS, RAW_COLUMNS


@pytest.fixture
def make_frame():
    """Build an indicator frame; every column defaults to NaN so a test sets only what it needs."""
    def _make(rows: list[dict]) -> pd.DataFrame:
        df = pd.DataFrame(rows)
        for col in ["ts", *RAW_COLUMNS, *INDICATOR_COLUMNS]:
            if col not in df:
                df[col] = np.nan
        if df["ts"].isna().all():
            df["ts"] = [1_700_000_000 + i * 3600 for i in range(len(df))]
        return df.astype(float).astype({"ts": "int64"})
    return _make