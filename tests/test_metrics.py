import math

import numpy as np
import pandas as pd
import pytest

from stockrank import metrics


def _prices(daily_returns: dict[str, np.ndarray], start="2020-01-01") -> pd.DataFrame:
    n = len(next(iter(daily_returns.values())))
    idx = pd.bdate_range(start, periods=n)
    return pd.DataFrame({k: 100 * np.cumprod(1 + r) for k, r in daily_returns.items()}, index=idx)


def test_cagr_and_undefined_cases():
    assert metrics.cagr(121, 100, 2) == pytest.approx(0.10)
    assert math.isnan(metrics.cagr(100, -5, 3))
    assert math.isnan(metrics.cagr(None, 100, 3))


def test_pct_change_uses_absolute_base():
    assert metrics.pct_change(-0.5, -1.0) == pytest.approx(0.5)
    assert math.isnan(metrics.pct_change(1, 0))


def test_eps_variability_steady_vs_lumpy():
    steady = [1.0 + 0.01 * i for i in range(12)][::-1]
    lumpy = [1, 3, 0.2, 2, 0.5, 4, 1, 0.1, 3, 1, 2, 0.3]
    assert metrics.eps_variability(steady) < metrics.eps_variability(lumpy)
    assert math.isnan(metrics.eps_variability([1.0] * 11))


def test_revenue_acceleration():
    # Newest first. q1..q4 grew 5% YoY (105 vs 100); q0 grew 20% YoY (126 vs 105).
    s = [126.0, 105.0, 105.0, 105.0, 105.0, 100.0, 100.0, 100.0, 100.0]
    acc = metrics.revenue_acceleration(s)
    assert acc == pytest.approx(0.20 - 0.05)
    assert math.isnan(metrics.revenue_acceleration(s[:8]))


def test_recommendation_trend():
    now = {"strongBuy": 10, "buy": 10, "hold": 0, "sell": 0, "strongSell": 0}
    before = {"strongBuy": 5, "buy": 5, "hold": 10, "sell": 0, "strongSell": 0}
    rows = [now, before, before, before]
    assert metrics.recommendation_trend(rows, 3) == pytest.approx(1.0 - 0.5)
    assert math.isnan(metrics.recommendation_trend(rows[:3], 3))


def test_average_surprise_clips_outliers():
    pairs = [(1.1, 1.0), (0.9, 1.0), (10.0, 0.1), (1.0, 1.0)]
    assert metrics.average_surprise(pairs) == pytest.approx((0.1 - 0.1 + 1.0 + 0.0) / 4)


def test_analyst_upside_adjusted():
    assert metrics.analyst_upside_adjusted(100, 120, 10) == pytest.approx(0.20)
    assert metrics.analyst_upside_adjusted(100, 120, 1) == pytest.approx(0.04)
    assert math.isnan(metrics.analyst_upside_adjusted(100, None, 10))


def test_derive_info_conversions():
    info = {"currentPrice": 50.0, "forwardEps": 5.0, "debtToEquity": 150.0, "returnOnEquity": 0.2,
            "grossMargins": 0.0, "ebitda": 10.0, "enterpriseValue": 100.0, "marketCap": 80.0}
    out = metrics.derive_info(info)
    assert out["earnings_yield"] == pytest.approx(0.10)
    assert out["debt_to_equity"] == pytest.approx(1.5)
    assert out["ebitda_ev"] == pytest.approx(0.10)
    assert "gross_margin" not in out          # Yahoo's 0.0 means "no gross-profit line"


def test_derive_info_negative_equity_drops_roe():
    out = metrics.derive_info({"currentPrice": 10, "debtToEquity": -300.0, "returnOnEquity": 5.0})
    assert "roe" not in out and "debt_to_equity" not in out


def test_eps_revisions_from_trend():
    trend = pd.DataFrame({"current": [2.2, 3.3], "7daysAgo": [2.2, 3.3], "30daysAgo": [2.0, 3.0],
                          "60daysAgo": [2.0, 3.0], "90daysAgo": [2.2, 3.3]}, index=["0y", "+1y"])
    out = metrics.eps_revisions_from_trend(trend)
    assert out["eps_rev_30d"] == pytest.approx(0.10)
    assert out["eps_rev_90d"] == pytest.approx(0.0)
    assert out["eps_fy1"] == 3.3


def test_statement_growth_prefers_eps_then_net_income():
    cols = pd.to_datetime(["2025-12-31", "2024-12-31", "2023-12-31", "2022-12-31"])
    inc = pd.DataFrame([[133.1, 121, 110, 100], [2.662, 2.42, 2.2, 2.0]],
                       index=["Total Revenue", "Diluted EPS"], columns=cols)
    out = metrics.statement_growth(inc)
    assert out["rev_cagr_3y"] == pytest.approx(0.10)
    assert out["eps_cagr_3y"] == pytest.approx(0.10)
    assert out["_eps_basis"] == "eps"
    ni = inc.rename(index={"Diluted EPS": "Net Income"})
    assert metrics.statement_growth(ni)["_eps_basis"] == "net_income"


def test_ttm_free_cash_flow_needs_four_consecutive_quarters():
    cols = pd.to_datetime(["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"])
    cf = pd.DataFrame([[10, 20, 30, 40, np.nan]], index=["Free Cash Flow"], columns=cols)
    assert metrics.ttm_free_cash_flow(cf) == 100
    assert math.isnan(metrics.ttm_free_cash_flow(cf.iloc[:, :3]))


def test_price_metrics_known_values():
    n = 300
    up = np.full(n, 0.001)                       # steady climb
    rng = np.random.default_rng(1)
    bench = rng.normal(0.0004, 0.01, n)
    lev = 2 * bench                              # beta exactly 2
    px = _prices({"UP": up, "LEV": lev, "BENCH": bench})
    pm = metrics.price_metrics(px[["UP", "LEV"]], px["BENCH"])
    assert pm.loc["UP", "mom_12_1"] == pytest.approx(1.001 ** 231 - 1, rel=1e-6)
    assert pm.loc["UP", "vol_1y"] == pytest.approx(0.0, abs=1e-9)
    assert pm.loc["UP", "ma200_gap"] > 0 and pm.loc["UP", "trend_strength"] > 0
    assert pm.loc["LEV", "beta_1y"] == pytest.approx(2.0, rel=1e-6)
    assert pm.loc["UP", "rel_mdd_1y"] >= 0     # never fell; the benchmark did


def test_price_metrics_short_history_is_missing():
    px = _prices({"A": np.full(100, 0.001), "B": np.full(100, 0.0)})
    pm = metrics.price_metrics(px[["A"]], px["B"])
    assert math.isnan(pm.loc["A", "mom_12_1"])
    assert math.isnan(pm.loc["A", "vol_1y"])
    assert not math.isnan(pm.loc["A", "ma50_gap"])


def test_price_metrics_delisted_stock_is_missing():
    px = _prices({"A": np.full(300, 0.001), "B": np.full(300, 0.0005)})
    px.loc[px.index[-20:], "A"] = np.nan
    pm = metrics.price_metrics(px[["A"]], px["B"])
    assert pm.loc["A"].isna().all()


def test_max_drawdown():
    s = pd.Series([100, 120, 60, 90, 130])
    assert metrics.max_drawdown(s) == pytest.approx(-0.5)
