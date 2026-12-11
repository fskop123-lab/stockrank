"""yfinance: the primary source. Prices in batches, then per-ticker data groups."""
from __future__ import annotations

import logging
import math
import time

import pandas as pd
import yfinance as yf

from .. import config, metrics
from ..ratelimit import RateLimited, with_backoff

log = logging.getLogger(__name__)
SOURCE = "yfinance"


def download_prices(tickers: list[str], start: str | None = None, period: str | None = None) -> pd.DataFrame:
    """Adjusted closes for many tickers in batches. Missing tickers come back as absent columns."""
    frames = []
    for i in range(0, len(tickers), config.PRICE_BATCH):
        chunk = tickers[i:i + config.PRICE_BATCH]

        def get(chunk=chunk):
            df = yf.download(chunk, start=start, period=None if start else (period or "1mo"),
                             auto_adjust=True, progress=False, threads=True, group_by="column")
            close = _close_frame(df, chunk)
            if close.dropna(how="all", axis=1).empty and len(chunk) > 3:
                # Every ticker failing at once is almost always throttling, not delistings.
                raise RateLimited(f"empty price batch of {len(chunk)} tickers")
            return close

        try:
            frames.append(with_backoff(get, retries=4, base=5.0, label="yf.download"))
        except Exception as exc:  # noqa: BLE001
            log.error("price batch %d failed: %s", i // config.PRICE_BATCH, exc)
        time.sleep(config.PRICE_BATCH_PAUSE)
    if not frames:
        return pd.DataFrame()
    wide = pd.concat(frames, axis=1)
    wide = wide.loc[:, ~wide.columns.duplicated()]
    wide.index = pd.to_datetime(wide.index).tz_localize(None).normalize()
    return wide.dropna(how="all", axis=1)


def _close_frame(df: pd.DataFrame, chunk: list[str]) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        level0 = df.columns.get_level_values(0)
        if "Close" in level0:
            return df["Close"].copy()
        return df.xs("Close", axis=1, level=1).copy()
    if "Close" in df.columns:  # single ticker, flat columns
        return df[["Close"]].rename(columns={"Close": chunk[0]})
    return pd.DataFrame()


def fetch_info(ticker: str) -> tuple[dict, dict]:
    """Quote, valuation, margins, analyst targets and ratings. One request."""
    info = with_backoff(lambda: yf.Ticker(ticker).info, label=f"info {ticker}")
    if not info or len(info) < 5:
        raise ValueError("empty info (delisted or unknown ticker)")
    values = metrics.derive_info(info)
    if "price" not in values:
        raise ValueError("no price in info")
    text = {"name": info.get("shortName") or info.get("longName"),
            "yahoo_sector": info.get("sector"), "industry": info.get("industry")}
    return values, text


def fetch_trend(ticker: str) -> dict:
    """EPS estimate trend: current estimate vs. 30 and 90 days ago."""
    trend = with_backoff(lambda: yf.Ticker(ticker).eps_trend, label=f"eps_trend {ticker}")
    return metrics.eps_revisions_from_trend(trend)


def fetch_statements(ticker: str) -> tuple[dict, dict]:
    """Annual income statement (3y growth) and quarterly cash flow (TTM free cash flow).

    Returns (values, source_notes).
    """
    t = yf.Ticker(ticker)
    annual = with_backoff(lambda: t.income_stmt, label=f"income_stmt {ticker}")
    time.sleep(config.YF_DELAY)
    qcf = with_backoff(lambda: t.quarterly_cashflow, label=f"quarterly_cashflow {ticker}")
    values, notes = {}, {}
    growth = metrics.statement_growth(annual)
    basis = growth.pop("_eps_basis", "eps")
    values.update(growth)
    if "eps_cagr_3y" in values and basis == "net_income":
        notes["eps_cagr_3y"] = f"{SOURCE} (net income, no EPS line)"
    fcf = metrics.ttm_free_cash_flow(qcf)
    if not math.isnan(fcf):
        values["fcf_ttm"] = fcf
    return values, notes


def fetch_recommendations(ticker: str) -> dict:
    """Fallback for Finnhub: Yahoo's monthly buy/hold/sell counts (rows 0m, -1m, -2m, -3m)."""
    df = with_backoff(lambda: yf.Ticker(ticker).recommendations, label=f"recommendations {ticker}")
    if df is None or df.empty:
        return {}
    rows = df.to_dict("records")
    trend = metrics.recommendation_trend(rows, 3)
    return {} if math.isnan(trend) else {"reco_trend_3m": trend}


def fetch_earnings_history(ticker: str) -> dict:
    """Fallback for Finnhub: last 4 quarters of actual vs. estimated EPS."""
    df = with_backoff(lambda: yf.Ticker(ticker).earnings_history, label=f"earnings_history {ticker}")
    if df is None or df.empty or "epsActual" not in df.columns:
        return {}
    df = df.sort_index(ascending=False)
    s = metrics.average_surprise(zip(df["epsActual"], df["epsEstimate"]))
    return {} if math.isnan(s) else {"eps_surprise_4q": s}
