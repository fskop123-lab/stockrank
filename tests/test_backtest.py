import numpy as np
import pandas as pd
import pytest

from stockrank import backtest
from stockrank.factors import TIERS


def _synthetic(n_stocks=80, years=5, seed=3):
    """Stocks with persistent drifts: momentum genuinely predicts returns here."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2019-01-01", periods=252 * years)
    drifts = np.linspace(-0.30, 0.50, n_stocks) / 252
    rets = drifts + rng.normal(0, 0.012, (len(idx), n_stocks))
    px = pd.DataFrame(100 * np.cumprod(1 + rets, axis=0), index=idx,
                      columns=[f"S{i:02d}" for i in range(n_stocks)])
    bench = pd.Series(100 * np.cumprod(1 + rng.normal(0.0003, 0.01, len(idx))), index=idx)
    sectors = pd.Series(["A", "B"] * (n_stocks // 2), index=px.columns)
    return px, bench, sectors


def test_perf_stats_known_values():
    r = pd.Series([0.10, -0.10, 0.10, -0.10])
    s = backtest.perf_stats(r, pd.Series([0.0, 0.0, 0.0, 0.0]))
    assert s["MaxDD"] == pytest.approx(0.9801 / 1.1 - 1)   # peak 1.10, trough 0.9801
    assert s["HitRate"] == pytest.approx(0.5)
    assert s["CAGR"] == pytest.approx((1.1 * 0.9 * 1.1 * 0.9) ** 3 - 1)


def test_month_end_dates_drop_unfinished_month():
    idx = pd.bdate_range("2026-01-01", "2026-03-17")
    ends = backtest.month_end_dates(idx)
    assert [d.month for d in ends] == [1, 2]


def test_backtest_finds_persistent_momentum():
    px, bench, sectors = _synthetic()
    weights = {f: 0.0 for f in ["risk"]}           # risk is pure noise in this synthetic market
    res = backtest.run_backtest(px, bench, sectors, weights)
    assert list(res.stats.index[:6]) == TIERS
    assert res.stats.loc["S", "CAGR"] > res.stats.loc["F", "CAGR"]
    assert res.diagnostics.loc["mom_12_1", "mean_IC"] > 0
    assert res.steps_down
    assert "step down" in res.verdict
    assert len(res.monthly) >= 40


def test_backtest_flags_noise_inputs():
    px, bench, sectors = _synthetic()
    res = backtest.run_backtest(px, bench, sectors)
    # All stocks share the same volatility, so the volatility input carries no information.
    assert res.diagnostics.loc["vol_1y", "verdict"] in ("noise", "weak", "works backwards")


def test_backtest_needs_history():
    px, bench, sectors = _synthetic(years=1)
    with pytest.raises(ValueError):
        backtest.run_backtest(px.iloc[:200], bench.iloc[:200], sectors)
