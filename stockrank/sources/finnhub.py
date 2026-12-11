"""Finnhub free plan: recommendation trends, EPS surprises, quarterly series. 60 calls/minute."""
from __future__ import annotations

import logging
import math

import requests

from .. import config, metrics
from ..ratelimit import RateLimited, Throttle, with_backoff

log = logging.getLogger(__name__)
SOURCE = "finnhub"
BASE = "https://finnhub.io/api/v1"


class FinnhubError(Exception):
    pass


def finnhub_symbol(yahoo_ticker: str) -> str:
    return yahoo_ticker.replace("-", ".")  # BRK-B -> BRK.B


class FinnhubClient:
    def __init__(self, api_key: str, per_minute: int = config.FINNHUB_PER_MINUTE, session=None):
        self.session = session or requests.Session()
        # Header instead of ?token= so the key never shows up in logged URLs.
        self.session.headers.update({"X-Finnhub-Token": api_key, "User-Agent": config.USER_AGENT})
        self.throttle = Throttle.per_minute(per_minute)
        self.calls = 0

    def _get(self, path: str, **params):
        def call():
            self.throttle.wait()
            self.calls += 1
            r = self.session.get(f"{BASE}{path}", params=params, timeout=20)
            if r.status_code == 429:
                raise RateLimited("finnhub 429")
            if r.status_code in (401, 403):
                raise FinnhubError(f"{path}: HTTP {r.status_code} (bad key or not on the free plan)")
            r.raise_for_status()
            return r.json()

        return with_backoff(call, retries=5, base=3.0, label=f"finnhub {path}")

    def recommendation_trend(self, ticker: str) -> dict:
        rows = self._get("/stock/recommendation", symbol=finnhub_symbol(ticker)) or []
        rows = sorted(rows, key=lambda r: r.get("period", ""), reverse=True)
        trend = metrics.recommendation_trend(rows, 3)
        return {} if math.isnan(trend) else {"reco_trend_3m": trend}

    def earnings_surprise(self, ticker: str) -> dict:
        rows = self._get("/stock/earnings", symbol=finnhub_symbol(ticker), limit=4) or []
        rows = sorted(rows, key=lambda r: r.get("period", ""), reverse=True)
        s = metrics.average_surprise((r.get("actual"), r.get("estimate")) for r in rows)
        return {} if math.isnan(s) else {"eps_surprise_4q": s}

    def basic_financials(self, ticker: str) -> tuple[dict, dict]:
        """Earnings variability and revenue acceleration from quarterly series; 3y growth fallbacks.

        Returns (values, source_notes).
        """
        data = self._get("/stock/metric", symbol=finnhub_symbol(ticker), metric="all") or {}
        quarterly = (data.get("series") or {}).get("quarterly") or {}
        m = data.get("metric") or {}
        values, notes = {}, {}

        def series(name):
            pts = sorted(quarterly.get(name) or [], key=lambda p: p.get("period", ""), reverse=True)
            return [p.get("v") for p in pts]

        var = metrics.eps_variability(series("eps"))
        if not math.isnan(var):
            values["eps_variability"] = var
        acc = metrics.revenue_acceleration(series("salesPerShare"))
        if not math.isnan(acc):
            values["rev_accel"] = acc
            notes["rev_accel"] = f"{SOURCE} (quarterly sales per share)"
        else:
            q, ttm = m.get("revenueGrowthQuarterlyYoy"), m.get("revenueGrowthTTMYoy")
            approx = metrics.safe_div(q, 100) - metrics.safe_div(ttm, 100)
            if not math.isnan(approx):
                values["rev_accel"] = approx
                notes["rev_accel"] = f"{SOURCE} (quarterly YoY minus TTM YoY, approximation)"
        # 3-year growth, used only where yfinance statements have none.
        for ours, theirs in (("rev_cagr_3y_fh", "revenueGrowth3Y"), ("eps_cagr_3y_fh", "epsGrowth3Y")):
            v = metrics.safe_div(m.get(theirs), 100)
            if not math.isnan(v):
                values[ours] = v
        return values, notes
