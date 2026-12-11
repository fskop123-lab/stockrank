"""Pure functions that turn raw data into metric values. No network, no database.

Shared by the refresh job, the backtest and the tests, so live scores and backtest scores are
computed the same way.
"""
from __future__ import annotations

import math
from typing import Iterable, Sequence

import numpy as np
import pandas as pd

TRADING_DAYS = 252
PRICE_METRICS = ["mom_12_1", "ma200_gap", "ma50_gap", "trend_strength", "rs_6m",
                 "vol_1y", "beta_1y", "rel_mdd_1y"]
BENCH_DEPENDENT = ["rs_6m", "beta_1y", "rel_mdd_1y"]


def _num(v) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return math.nan
    return f if math.isfinite(f) else math.nan


def safe_div(a, b) -> float:
    a, b = _num(a), _num(b)
    if math.isnan(a) or math.isnan(b) or b == 0:
        return math.nan
    return a / b


def cagr(new, old, years: float) -> float:
    """Compound annual growth; undefined unless both ends are positive."""
    new, old = _num(new), _num(old)
    if math.isnan(new) or math.isnan(old) or new <= 0 or old <= 0 or years <= 0:
        return math.nan
    return (new / old) ** (1.0 / years) - 1.0


def pct_change(cur, ago) -> float:
    """(cur - ago) / |ago|, so a move from -1 to -0.5 reads as +50%."""
    cur, ago = _num(cur), _num(ago)
    if math.isnan(cur) or math.isnan(ago) or ago == 0:
        return math.nan
    return (cur - ago) / abs(ago)


def eps_variability(quarterly_eps_newest_first: Sequence[float], n: int = 12) -> float:
    """std of year-over-year EPS changes (8 of them) / mean |EPS| over 12 quarters. Lower = steadier."""
    e = [_num(x) for x in quarterly_eps_newest_first[:n]]
    if len(e) < n or any(math.isnan(x) for x in e):
        return math.nan
    diffs = [e[i] - e[i + 4] for i in range(n - 4)]
    scale = float(np.mean(np.abs(e)))
    if scale < 1e-9:
        return math.nan
    return float(np.std(diffs, ddof=1)) / scale


def revenue_acceleration(quarterly_newest_first: Sequence[float]) -> float:
    """Latest quarter's YoY growth minus the average YoY growth of the 4 quarters before it."""
    s = [_num(x) for x in quarterly_newest_first[:9]]
    if len(s) < 9 or any(math.isnan(x) or x <= 0 for x in s):
        return math.nan
    yoy = [s[k] / s[k + 4] - 1.0 for k in range(5)]
    return yoy[0] - float(np.mean(yoy[1:5]))


def net_bullish(row: dict) -> float:
    keys = ("strongBuy", "buy", "hold", "sell", "strongSell")
    vals = {k: _num(row.get(k, 0)) for k in keys}
    if any(math.isnan(v) for v in vals.values()):
        return math.nan
    total = sum(vals.values())
    if total <= 0:
        return math.nan
    return (vals["strongBuy"] + vals["buy"] - vals["sell"] - vals["strongSell"]) / total


def recommendation_trend(rows_newest_first: Sequence[dict], months: int = 3) -> float:
    """Change in net bullish share between the latest month and `months` months earlier."""
    if len(rows_newest_first) <= months:
        return math.nan
    return net_bullish(rows_newest_first[0]) - net_bullish(rows_newest_first[months])


def average_surprise(pairs: Iterable[tuple[float, float]], last: int = 4, clip: float = 1.0) -> float:
    """Mean of (actual - estimate) / |estimate| over the last quarters, each clipped to ±clip."""
    vals = []
    for actual, estimate in list(pairs)[:last]:
        s = pct_change(actual, estimate)
        if not math.isnan(s):
            vals.append(max(-clip, min(clip, s)))
    return float(np.mean(vals)) if vals else math.nan


def analyst_upside_adjusted(price, target_mean, n_analysts, full_coverage: int = 5) -> float:
    """(target / price - 1) scaled by min(1, analysts / full_coverage)."""
    up = safe_div(target_mean, price)
    n = _num(n_analysts)
    if math.isnan(up) or math.isnan(n) or n <= 0:
        return math.nan
    return (up - 1.0) * min(1.0, n / full_coverage)


def derive_info(info: dict) -> dict:
    """Map a yfinance `info` dict to our metric names."""
    def pick(*keys):
        for k in keys:
            v = _num(info.get(k))
            if not math.isnan(v):
                return v
        return math.nan

    price = pick("currentPrice", "regularMarketPrice", "previousClose")
    mcap = pick("marketCap")
    ev = pick("enterpriseValue")
    ebitda = pick("ebitda")
    fwd_eps = pick("forwardEps")
    de_pct = pick("debtToEquity")
    gm = pick("grossMargins")
    out = {
        "price": price,
        "market_cap": mcap,
        "forward_eps": fwd_eps,
        "earnings_yield": safe_div(fwd_eps, price),
        "ebitda_ev": safe_div(ebitda, ev) if ev > 0 else math.nan,
        "roe": pick("returnOnEquity"),
        # Yahoo reports 0.0 for companies without a gross-profit line (banks); that's missing, not 0%.
        "gross_margin": gm if gm != 0 else math.nan,
        "debt_to_equity": de_pct / 100.0,  # Yahoo gives D/E in percent
        "rev_growth_yoy": pick("revenueGrowth"),
        "eps_growth_yoy": pick("earningsQuarterlyGrowth", "earningsGrowth"),
        "target_mean": pick("targetMeanPrice"),
        "target_median": pick("targetMedianPrice"),
        "target_high": pick("targetHighPrice"),
        "target_low": pick("targetLowPrice"),
        "n_analysts": pick("numberOfAnalystOpinions"),
        "rec_mean": pick("recommendationMean"),
    }
    if out["debt_to_equity"] < 0:  # negative equity: ROE and D/E are not meaningful
        out["debt_to_equity"] = math.nan
        out["roe"] = math.nan
    return {k: v for k, v in out.items() if not math.isnan(v)}


def eps_revisions_from_trend(trend: pd.DataFrame) -> dict:
    """From yfinance eps_trend (index 0q/+1q/0y/+1y; columns current, 30daysAgo, 90daysAgo...).

    Averages the current-year and next-year revisions.
    """
    out = {}
    if trend is None or trend.empty:
        return out
    cols = {c.lower(): c for c in trend.columns}
    cur = cols.get("current")
    d30 = next((cols[c] for c in cols if c.startswith("30")), None)
    d90 = next((cols[c] for c in cols if c.startswith("90")), None)
    if cur is None:
        return out
    for label, col in (("eps_rev_30d", d30), ("eps_rev_90d", d90)):
        if col is None:
            continue
        vals = [pct_change(trend.at[p, cur], trend.at[p, col]) for p in ("0y", "+1y") if p in trend.index]
        vals = [v for v in vals if not math.isnan(v)]
        if vals:
            out[label] = float(np.mean(vals))
    for p, name in (("0y", "eps_fy0"), ("+1y", "eps_fy1")):
        if p in trend.index:
            v = _num(trend.at[p, cur])
            if not math.isnan(v):
                out[name] = v
    return out


def first_row(df: pd.DataFrame, candidates: Sequence[str]) -> pd.Series | None:
    if df is None or df.empty:
        return None
    for name in candidates:
        if name in df.index:
            row = pd.to_numeric(df.loc[name], errors="coerce")
            if isinstance(row, pd.DataFrame):
                row = row.iloc[0]
            row = row.dropna()
            if not row.empty:
                return row.sort_index(ascending=False)  # newest first
    return None


def statement_growth(annual_income: pd.DataFrame) -> dict:
    """3-year (or 2-year if that's all there is) CAGR of revenue and EPS from annual statements."""
    out, src = {}, {}
    rev = first_row(annual_income, ["Total Revenue", "Operating Revenue"])
    if rev is not None and len(rev) >= 3:
        n = min(3, len(rev) - 1)
        out["rev_cagr_3y"] = cagr(rev.iloc[0], rev.iloc[n], n)
    eps = first_row(annual_income, ["Diluted EPS", "Basic EPS"])
    src["eps_cagr_3y"] = "eps"
    if eps is None or len(eps) < 3:
        eps = first_row(annual_income, ["Net Income Common Stockholders", "Net Income"])
        src["eps_cagr_3y"] = "net_income"
    if eps is not None and len(eps) >= 3:
        n = min(3, len(eps) - 1)
        out["eps_cagr_3y"] = cagr(eps.iloc[0], eps.iloc[n], n)
    out = {k: v for k, v in out.items() if not math.isnan(v)}
    return out | {"_eps_basis": src["eps_cagr_3y"]} if out else out


def ttm_free_cash_flow(quarterly_cf: pd.DataFrame) -> float:
    """Sum of the 4 most recent quarters of free cash flow (operating cash flow minus capex)."""
    fcf = first_row(quarterly_cf, ["Free Cash Flow"])
    if fcf is None:
        ocf = first_row(quarterly_cf, ["Operating Cash Flow"])
        capex = first_row(quarterly_cf, ["Capital Expenditure"])
        if ocf is None or capex is None:
            return math.nan
        fcf = (ocf + capex).dropna().sort_index(ascending=False)  # capex is negative in Yahoo data
    if len(fcf) < 4:
        return math.nan
    newest = fcf.index[:4]
    span = (newest[0] - newest[3]).days if hasattr(newest[0], "year") else 270
    if span > 300:  # gap in the data: these aren't 4 consecutive quarters
        return math.nan
    return float(fcf.iloc[:4].sum())


# ---- price metrics ----------------------------------------------------------

def max_drawdown(prices: pd.DataFrame | pd.Series):
    """Worst peak-to-trough fall (negative number) of each column."""
    return (prices / prices.cummax() - 1.0).min()


def price_metrics(px: pd.DataFrame, bench: pd.Series) -> pd.DataFrame:
    """Price-based metrics as of the last row of `px` (daily adjusted closes).

    mom_12_1       P[t-21] / P[t-252] - 1           (12-month return skipping the last month)
    ma200_gap      P[t] / mean(P, 200 days) - 1
    ma50_gap       P[t] / mean(P, 50 days) - 1
    trend_strength min(ma50_gap, ma200_gap)          (> 0 only when above both averages)
    rs_6m          6-month return minus benchmark's 6-month return
    vol_1y         std of daily returns over 1 year * sqrt(252)
    beta_1y        cov(r, r_bench) / var(r_bench), daily, 1 year
    rel_mdd_1y     1-year max drawdown minus the benchmark's (negative = fell harder)
    """
    px = px.sort_index().ffill(limit=5)
    bench = bench.reindex(px.index).ffill(limit=5)
    out = pd.DataFrame(index=px.columns, columns=PRICE_METRICS, dtype=float)
    if len(px) < 60:
        return out

    last = px.iloc[-1]
    stale = px.iloc[-10:].isna().all()          # no price in the last 10 sessions: delisted/halted
    last[stale] = np.nan

    def at(k):  # price k sessions before the last row
        return px.iloc[-1 - k] if len(px) > k else pd.Series(np.nan, index=px.columns)

    if len(px) >= 253:
        out["mom_12_1"] = at(21) / at(252) - 1.0
    if len(px) >= 200:
        ma200 = px.iloc[-200:].mean()
        enough = px.iloc[-200:].notna().sum() >= 190
        out["ma200_gap"] = (last / ma200 - 1.0).where(enough)
    ma50 = px.iloc[-50:].mean()
    out["ma50_gap"] = (last / ma50 - 1.0).where(px.iloc[-50:].notna().sum() >= 45)
    out["trend_strength"] = out[["ma50_gap", "ma200_gap"]].min(axis=1, skipna=False)

    if len(px) >= 127 and pd.notna(bench.iloc[-1]) and pd.notna(bench.iloc[-127]):
        b6 = bench.iloc[-1] / bench.iloc[-127] - 1.0
        out["rs_6m"] = last / at(126) - 1.0 - b6

    if len(px) >= 253:
        win = px.iloc[-253:]
        rets = win.pct_change(fill_method=None).iloc[1:]
        brets = bench.iloc[-253:].pct_change(fill_method=None).iloc[1:]
        enough = rets.notna().sum() >= 240
        out["vol_1y"] = (rets.std() * math.sqrt(TRADING_DAYS)).where(enough)
        valid = rets.notna() & brets.notna().to_numpy()[:, None]
        r = rets.where(valid)
        b = pd.DataFrame(np.repeat(brets.to_numpy()[:, None], r.shape[1], axis=1),
                         index=r.index, columns=r.columns).where(valid)
        cov = ((r - r.mean()) * (b - b.mean())).mean()
        var = ((b - b.mean()) ** 2).mean()
        out["beta_1y"] = (cov / var).where(enough)
        bwin = bench.iloc[-252:]
        if bwin.notna().sum() >= 240:
            out["rel_mdd_1y"] = (max_drawdown(win.iloc[-252:]) - max_drawdown(bwin.dropna())).where(enough)

    out.loc[stale] = np.nan
    return out
