"""Settings, universes and secret loading. Nothing in here costs money."""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA_DIR = Path(os.environ.get("STOCKRANK_DATA_DIR", ROOT / "data"))
DB_PATH = DATA_DIR / "stockrank.sqlite"
LOCK_PATH = DATA_DIR / ".refresh.lock"
LOG_PATH = DATA_DIR / "refresh.log"

NY = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class Universe:
    key: str
    label: str
    benchmark: str
    wiki_urls: tuple[str, ...]  # tried in order; Wikipedia moves these tables now and then
    min_rows: int  # sanity check on the scraped table


UNIVERSES: dict[str, Universe] = {
    "sp500": Universe("sp500", "S&P 500", "SPY",
                      ("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",), 480),
    "nasdaq100": Universe("nasdaq100", "Nasdaq-100", "QQQ",
                          ("https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies",
                           "https://en.wikipedia.org/wiki/Nasdaq-100"), 95),
    "dow30": Universe("dow30", "Dow 30", "DIA",
                      ("https://en.wikipedia.org/wiki/List_of_Dow_Jones_Industrial_Average_companies",
                       "https://en.wikipedia.org/wiki/Dow_Jones_Industrial_Average"), 30),
    "sp400": Universe("sp400", "S&P 400 MidCap", "MDY",
                      ("https://en.wikipedia.org/wiki/List_of_S%26P_400_companies",), 380),
}
BENCHMARKS = sorted({u.benchmark for u in UNIVERSES.values()})

# ---- Refresh policy -------------------------------------------------------
PRICE_HISTORY_YEARS = 10
PRICE_BATCH = 100            # tickers per yf.download call
PRICE_BATCH_PAUSE = 1.5      # seconds between price batches
YF_DELAY = 0.35              # seconds between per-ticker Yahoo requests
FINNHUB_PER_MINUTE = 55      # free plan allows 60; keep a margin
FMP_DAILY_LIMIT = 250        # free plan
FMP_DAILY_SAFETY = 10        # never use the last 10 calls
FMP_RETRY_DAYS = 7           # ask FMP about the same ticker at most once a week
MAX_VALUE_AGE_DAYS = 45      # older stored values count as missing

# Data groups and how often each is refetched. "daily" means once after each market close.
GROUP_TTL = {
    "yf_info": "daily",       # price, targets, ratings, forward EPS, margins
    "yf_trend": "daily",      # EPS trend (current vs 7/30/60/90 days ago)
    "yf_statements": 7,       # annual income statement, quarterly cash flow (days)
    "fh_reco": 7,             # Finnhub monthly recommendation mix
    "fh_earnings": 7,         # Finnhub EPS surprises
    "fh_metric": 7,           # Finnhub quarterly series (EPS, sales per share)
}

MIN_SECTOR_SIZE = 8          # smaller sectors are z-scored against the whole index
MIN_COVERAGE = 0.5           # stocks below this share of inputs are not rated
FULL_COVERAGE_ANALYSTS = 5   # analyst upside is scaled down below this many analysts

USER_AGENT = "stockrank/1.0 (educational open-source stock ranking app)"

DISCLAIMER = "For educational and informational purposes only. Not investment advice."


def get_secret(name: str) -> str | None:
    """Read a key from the environment (.env locally) or st.secrets when deployed."""
    value = os.environ.get(name)
    if value:
        return value.strip()
    try:
        import streamlit as st

        value = st.secrets.get(name)
        return str(value).strip() if value else None
    except Exception:  # no secrets file, or not running under Streamlit
        return None


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None = None) -> str:
    return (dt or utcnow()).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def last_close(now: datetime | None = None) -> datetime:
    """Most recent weekday 16:30 New York time (close plus a buffer for data to settle).

    Exchange holidays are ignored: on a holiday the job just refetches unchanged data.
    """
    now = (now or utcnow()).astimezone(NY)
    day = now.date()
    candidate = datetime.combine(day, time(16, 30), tzinfo=NY)
    if now < candidate:
        day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return datetime.combine(day, time(16, 30), tzinfo=NY).astimezone(timezone.utc)


def market_date(now: datetime | None = None) -> str:
    """The trading date a refresh belongs to (YYYY-MM-DD, New York)."""
    return last_close(now).astimezone(NY).date().isoformat()


def is_stale(fetched_at: str | None, ttl, now: datetime | None = None) -> bool:
    if not fetched_at:
        return True
    fetched = parse_iso(fetched_at)
    now = now or utcnow()
    if ttl == "daily":
        return fetched < last_close(now)
    return now - fetched > timedelta(days=float(ttl))
