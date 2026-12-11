from contextlib import closing
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest
import requests

from stockrank import config, dataset, db, prices, universe
from stockrank.ratelimit import (BudgetExhausted, DailyBudget, RateLimited, Throttle, is_rate_limit,
                                 with_backoff)
from stockrank.sources.fmp import FMPClient


# ---- rate limiting -----------------------------------------------------------

def test_backoff_retries_rate_limits_then_succeeds():
    calls, sleeps = [], []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise RateLimited("429")
        return "ok"

    assert with_backoff(flaky, sleep=sleeps.append, base=1.0) == "ok"
    assert len(calls) == 3
    assert sleeps[1] > sleeps[0]              # exponential


def test_backoff_does_not_retry_real_errors():
    calls = []

    def broken():
        calls.append(1)
        raise ValueError("bad ticker")

    with pytest.raises(ValueError):
        with_backoff(broken, sleep=lambda s: None)
    assert len(calls) == 1


def test_backoff_gives_up_after_retries():
    with pytest.raises(RateLimited):
        with_backoff(lambda: (_ for _ in ()).throw(RateLimited("x")), retries=2, sleep=lambda s: None)


def test_is_rate_limit_detects_http_429():
    resp = requests.Response()
    resp.status_code = 429
    assert is_rate_limit(requests.HTTPError(response=resp))
    assert is_rate_limit(Exception("Too Many Requests. Rate limited. Try after a while."))
    assert not is_rate_limit(ValueError("no data"))


def test_throttle_spaces_calls():
    now = [0.0]
    slept = []

    def sleep(s):
        slept.append(s)
        now[0] += s

    t = Throttle.per_minute(60, clock=lambda: now[0], sleep=sleep)
    for _ in range(3):
        t.wait()
    assert slept == [pytest.approx(1.0), pytest.approx(1.0)]


def test_daily_budget_never_exceeds_cap():
    b = DailyBudget("fmp", limit=5, safety=2, today=lambda: "2026-01-01")
    assert [b.try_consume() for _ in range(5)] == [True, True, True, False, False]
    assert b.remaining() == 0
    tomorrow = DailyBudget("fmp", limit=5, safety=2, today=lambda: "2026-01-02")
    assert tomorrow.remaining() == 3


def test_fmp_client_stops_at_budget():
    class FakeSession:
        headers = {}
        calls = 0

        def get(self, *a, **k):
            FakeSession.calls += 1
            r = requests.Response()
            r.status_code = 200
            r._content = b'[{"earningsYieldTTM": 0.05, "evToEBITDATTM": 10, "grossProfitMarginTTM": 0.4}]'
            return r

    budget = DailyBudget("fmp", limit=3, safety=0, today=lambda: "2026-01-01")
    client = FMPClient("key", budget=budget, session=FakeSession())
    out = client.fundamentals("AAA")                 # 2 calls
    assert out["ebitda_ev"] == pytest.approx(0.1)
    client.fundamentals("BBB")                       # 1 call left: key-metrics only
    with pytest.raises(BudgetExhausted):
        client.fundamentals("CCC")
    assert FakeSession.calls == 3


# ---- cache -------------------------------------------------------------------

def test_metrics_roundtrip_with_provenance_and_staleness():
    with closing(db.connect()) as conn:
        db.upsert_metrics(conn, "AAA", {"roe": 0.2, "bad": float("nan"), "none": None}, "yfinance")
        db.upsert_metrics(conn, "AAA", {"gross_margin": 0.5}, "fmp", asof="2001-01-01T00:00:00Z")
        conn.commit()
        long = db.load_metrics(conn, ["AAA"])
    assert set(long["metric"]) == {"roe"}            # NaN/None skipped, stale value dropped
    assert long.iloc[0]["source"] == "yfinance"


def test_resolve_metrics_picks_benchmark_and_fallbacks():
    long = pd.DataFrame([
        ("AAA", "rs_6m@SPY", 0.1, "c", "t"), ("AAA", "rs_6m@QQQ", 0.9, "c", "t"),
        ("AAA", "rev_cagr_3y", 0.05, "yfinance", "t"), ("AAA", "rev_cagr_3y_fh", 0.07, "finnhub", "t"),
        ("BBB", "rev_cagr_3y_fh", 0.08, "finnhub", "t"),
    ], columns=["ticker", "metric", "value", "source", "asof"])
    out = dataset.resolve_metrics(long, "SPY").set_index(["ticker", "metric"])
    assert out.loc[("AAA", "rs_6m"), "value"] == 0.1
    assert out.loc[("AAA", "rev_cagr_3y"), "value"] == 0.05      # primary wins
    assert out.loc[("BBB", "rev_cagr_3y"), "source"] == "finnhub"  # fallback fills the gap


def test_prices_roundtrip_and_rebase_detection():
    idx = pd.bdate_range("2026-01-01", periods=5)
    wide = pd.DataFrame({"AAA": [1.0, 2, 3, 4, 5], "BBB": [10.0, 10, 10, 10, np.nan]}, index=idx)
    with closing(db.connect()) as conn:
        db.upsert_prices(conn, wide)
        conn.commit()
        back = db.load_prices(conn, ["AAA", "BBB"])
    assert back.shape == (5, 2) and back.loc[idx[-1], "BBB"] != back.loc[idx[-1], "BBB"]
    fresh = wide.copy()
    fresh["AAA"] = fresh["AAA"] * 0.98                            # dividend re-based history
    assert prices.needs_rebase(back, fresh) == ["AAA"]


def test_fetch_log_failure_keeps_last_good_time():
    with closing(db.connect()) as conn:
        db.mark_fetch(conn, "AAA", "yf_info", True)
        first = db.last_fetch(conn, "AAA", "yf_info")
        db.mark_fetch(conn, "AAA", "yf_info", False)
        assert db.last_fetch(conn, "AAA", "yf_info") == first


def test_is_stale_daily_uses_last_close():
    # Wednesday 2026-12-09 22:00 UTC = 17:00 New York, after the close.
    now = datetime(2026, 12, 9, 22, 0, tzinfo=timezone.utc)
    assert config.is_stale("2026-12-09T20:00:00Z", "daily", now)    # fetched before the close
    assert not config.is_stale("2026-12-09T21:45:00Z", "daily", now)
    assert config.is_stale(None, 7, now)
    assert not config.is_stale("2026-12-05T00:00:00Z", 7, now)


def test_last_close_skips_weekend():
    sunday = datetime(2026, 12, 13, 15, 0, tzinfo=timezone.utc)
    assert config.market_date(sunday) == "2026-12-11"


# ---- constituents -------------------------------------------------------------

HTML = """<table><tr><th>Symbol</th><th>Security</th><th>GICS Sector</th><th>GICS Sub-Industry</th></tr>
<tr><td>BRK.B</td><td>Berkshire</td><td>Financials</td><td>Insurance</td></tr>
<tr><td>AAPL</td><td>Apple</td><td>Information Technology</td><td>Hardware</td></tr>
<tr><td>NYSE: MMM</td><td>3M</td><td>Industrials</td><td>Conglomerates</td></tr></table>"""


def test_parse_constituents_cleans_tickers():
    df = universe.parse_constituents(HTML, min_rows=3)
    assert list(df["ticker"]) == ["BRK-B", "AAPL", "MMM"]
    assert df.loc[0, "sector"] == "Financials"
    with pytest.raises(ValueError):
        universe.parse_constituents(HTML, min_rows=10)


def test_fill_sectors_uses_gics_then_yahoo():
    df = pd.DataFrame({"ticker": ["A", "B", "C"], "name": ["a", "b", "c"],
                       "sector": [None, "Unknown", "Energy"], "sub_industry": [None] * 3})
    out = universe.fill_sectors(df, {"A": "Utilities"}, {"B": "Technology"})
    assert list(out["sector"]) == ["Utilities", "Information Technology", "Energy"]
