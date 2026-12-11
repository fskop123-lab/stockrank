"""Financial Modeling Prep, free plan: fallback fundamentals only, never more than the daily budget."""
from __future__ import annotations

import logging
import math

import requests

from .. import config, metrics
from ..ratelimit import BudgetExhausted, DailyBudget, RateLimited, with_backoff

log = logging.getLogger(__name__)
SOURCE = "fmp"
BASE = "https://financialmodelingprep.com/stable"


class FMPError(Exception):
    pass


def _first(d: dict, *keys) -> float:
    for k in keys:
        v = metrics._num(d.get(k))
        if not math.isnan(v):
            return v
    return math.nan


class FMPClient:
    def __init__(self, api_key: str, budget: DailyBudget | None = None, session=None):
        self.key = api_key
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": config.USER_AGENT})
        self.budget = budget or DailyBudget("fmp", config.FMP_DAILY_LIMIT, config.FMP_DAILY_SAFETY)

    def _get(self, endpoint: str, symbol: str) -> dict:
        if not self.budget.try_consume():
            raise BudgetExhausted("FMP daily budget used up")

        def call():
            r = self.session.get(f"{BASE}/{endpoint}", params={"symbol": symbol, "apikey": self.key},
                                 timeout=20)
            if r.status_code == 429:
                raise RateLimited("fmp 429")
            if r.status_code in (401, 402, 403):
                raise FMPError(f"{endpoint}: HTTP {r.status_code} (bad key or not on the free plan)")
            r.raise_for_status()
            return r.json()

        data = with_backoff(call, retries=2, base=5.0, label=f"fmp {endpoint}")
        if isinstance(data, dict) and ("Error Message" in data or "error" in data):
            raise FMPError(str(data.get("Error Message") or data.get("error"))[:200])
        if isinstance(data, list):
            return data[0] if data else {}
        return data or {}

    def remaining(self) -> int:
        return self.budget.remaining()

    def fundamentals(self, ticker: str) -> dict:
        """TTM value and quality ratios. Two calls (key-metrics-ttm, ratios-ttm)."""
        km = self._get("key-metrics-ttm", ticker)
        ratios = self._get("ratios-ttm", ticker) if self.budget.remaining() > 0 else {}
        ev_ebitda = _first(km, "evToEBITDATTM", "enterpriseValueOverEBITDATTM")
        out = {
            # FMP's earnings yield is trailing, not forward; the source label says so.
            "earnings_yield": _first(km, "earningsYieldTTM"),
            "ebitda_ev": 1.0 / ev_ebitda if ev_ebitda and ev_ebitda > 0 else math.nan,
            "fcf_yield": _first(km, "freeCashFlowYieldTTM"),
            "roe": _first(km, "returnOnEquityTTM") if not math.isnan(_first(km, "returnOnEquityTTM"))
            else _first(ratios, "returnOnEquityTTM"),
            "gross_margin": _first(ratios, "grossProfitMarginTTM"),
            "debt_to_equity": _first(ratios, "debtToEquityRatioTTM", "debtEquityRatioTTM"),
            "market_cap": _first(km, "marketCap", "marketCapTTM"),
        }
        if out["debt_to_equity"] < 0:
            out["debt_to_equity"] = math.nan
            out["roe"] = math.nan
        if out["gross_margin"] == 0:
            out["gross_margin"] = math.nan
        return {k: v for k, v in out.items() if not math.isnan(v)}
