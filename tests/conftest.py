import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Every test gets its own empty database; nothing touches data/."""
    from stockrank import config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.sqlite")
    monkeypatch.setattr(config, "LOCK_PATH", tmp_path / ".lock")
    monkeypatch.delenv("FMP_API_KEY", raising=False)
    monkeypatch.delenv("FINNHUB_API_KEY", raising=False)
    return tmp_path


@pytest.fixture
def universe_frame():
    """100 synthetic stocks in 4 sectors, every metric present, deterministic."""
    from stockrank.factors import METRICS

    rng = np.random.default_rng(7)
    n = 100
    idx = [f"T{i:03d}" for i in range(n)]
    df = pd.DataFrame(index=idx)
    df["sector"] = ["Tech", "Health", "Energy", "Banks"][0:4] * (n // 4)
    for m in METRICS:
        df[m.key] = rng.normal(0.1, 0.05, n)
    df["earnings_yield"] = rng.uniform(0.02, 0.10, n)
    df["price"] = 100.0
    df["target_mean"] = rng.uniform(90, 140, n)
    df["n_analysts"] = 10
    df["rec_mean"] = rng.uniform(1.5, 3.5, n)
    return df
