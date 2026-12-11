"""Index constituents from Wikipedia (pandas.read_html)."""
from __future__ import annotations

import logging
import re
from io import StringIO

import pandas as pd
import requests

from . import config
from .ratelimit import with_backoff

log = logging.getLogger(__name__)

# Yahoo's sector names -> GICS, used only when Wikipedia gives no GICS sector.
YAHOO_TO_GICS = {
    "Technology": "Information Technology",
    "Financial Services": "Financials",
    "Consumer Cyclical": "Consumer Discretionary",
    "Consumer Defensive": "Consumer Staples",
    "Healthcare": "Health Care",
    "Industrials": "Industrials",
    "Energy": "Energy",
    "Utilities": "Utilities",
    "Real Estate": "Real Estate",
    "Basic Materials": "Materials",
    "Communication Services": "Communication Services",
}

_TICKER_COLS = ("symbol", "ticker", "ticker symbol")
_NAME_COLS = ("security", "company", "name")


def clean_ticker(raw) -> str | None:
    """'BRK.B' -> 'BRK-B' (Yahoo format); strips footnotes and exchange prefixes."""
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return None
    text = re.sub(r"\[.*?\]", "", str(raw)).strip().upper()
    text = text.split(":")[-1].strip()
    text = text.split()[0] if text else ""
    text = text.replace(".", "-")
    return text if re.fullmatch(r"[A-Z][A-Z0-9\-]{0,9}", text) else None


def _flatten(df: pd.DataFrame) -> pd.DataFrame:
    if isinstance(df.columns, pd.MultiIndex):
        df = df.copy()
        df.columns = [str(c[-1]) for c in df.columns]
    df.columns = [re.sub(r"\[.*?\]", "", str(c)).strip() for c in df.columns]
    return df


def parse_constituents(html: str, min_rows: int) -> pd.DataFrame:
    """Pick the first table with a ticker column and at least `min_rows` rows."""
    tables = pd.read_html(StringIO(html))
    for raw in tables:
        t = _flatten(raw)
        lower = {c.lower(): c for c in t.columns}
        tcol = next((lower[c] for c in _TICKER_COLS if c in lower), None)
        if tcol is None or len(t) < min_rows:
            continue
        ncol = next((lower[c] for c in _NAME_COLS if c in lower), None)
        scol = lower.get("gics sector")
        sub = lower.get("gics sub-industry")
        out = pd.DataFrame({
            "ticker": t[tcol].map(clean_ticker),
            "name": t[ncol].astype(str) if ncol else None,
            "sector": t[scol].astype(str) if scol else None,
            "sub_industry": t[sub].astype(str) if sub else None,
        })
        out = out.dropna(subset=["ticker"]).drop_duplicates("ticker").reset_index(drop=True)
        if len(out) >= min_rows:
            return out
    raise ValueError(f"no constituents table with >= {min_rows} rows found")


def fetch_constituents(universe_key: str) -> pd.DataFrame:
    u = config.UNIVERSES[universe_key]
    errors = []
    for url in u.wiki_urls:
        def get(url=url):
            r = requests.get(url, headers={"User-Agent": config.USER_AGENT}, timeout=30)
            r.raise_for_status()
            return r.text

        try:
            df = parse_constituents(with_backoff(get, retries=3, label=f"wikipedia {universe_key}"),
                                    u.min_rows)
        except Exception as exc:  # noqa: BLE001 - try the next URL
            errors.append(f"{url}: {exc}")
            continue
        log.info("%s: %d constituents from %s", u.label, len(df), url)
        return df
    raise ValueError("; ".join(errors))


def fill_sectors(df: pd.DataFrame, gics_map: dict[str, str], yahoo_sector: dict[str, str]) -> pd.DataFrame:
    """Fill missing GICS sectors from other index tables, then from Yahoo's sector names."""
    df = df.copy()
    filled = []
    for ticker, sector in zip(df["ticker"], df["sector"]):
        if pd.isna(sector) or str(sector) in ("None", "nan", "", "Unknown"):
            sector = gics_map.get(ticker) or YAHOO_TO_GICS.get(yahoo_sector.get(ticker, ""))
        filled.append(sector or "Unknown")
    df["sector"] = pd.Series(filled, index=df.index, dtype=object)
    return df
