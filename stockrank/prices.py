"""Incremental price cache: full history once, then only recent days.

Adjusted prices are re-based whenever a stock pays a dividend or splits. When the recent
re-download disagrees with what's stored on overlapping days, that ticker's whole history is
downloaded again so the series stays internally consistent.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Callable

import pandas as pd

from . import config, db
from .sources import yahoo

log = logging.getLogger(__name__)
REBASE_TOLERANCE = 0.002  # 0.2%


def needs_rebase(stored: pd.DataFrame, fresh: pd.DataFrame, tol: float = REBASE_TOLERANCE) -> list[str]:
    """Tickers whose fresh prices differ from stored ones on shared dates by more than tol."""
    out = []
    for t in fresh.columns.intersection(stored.columns):
        both = pd.concat([stored[t], fresh[t]], axis=1, keys=["old", "new"]).dropna()
        if both.empty:
            continue
        ratio = (both["new"] / both["old"]).median()
        if abs(ratio - 1.0) > tol:
            out.append(t)
    return out


def update_prices(conn, tickers: list[str], years: int = config.PRICE_HISTORY_YEARS,
                  progress: Callable[[float, str], None] | None = None) -> dict:
    progress = progress or (lambda f, m: None)
    tickers = list(dict.fromkeys(tickers))
    bounds = db.price_bounds(conn)
    today = date.today()
    target_last = pd.Timestamp(config.last_close()).tz_convert(config.NY).date()
    start_full = (today - timedelta(days=365 * years + 10)).isoformat()

    full, recent = [], []
    for t in tickers:
        if t not in bounds.index:
            full.append(t)
            continue
        last = date.fromisoformat(bounds.at[t, "last"])
        if (today - last).days > 30:
            full.append(t)
        elif last < target_last:
            recent.append(t)
    report = {"full": len(full), "incremental": len(recent), "rebased": 0, "failed": []}

    if recent:
        progress(0.0, f"Updating recent prices for {len(recent)} tickers")
        oldest_last = min(date.fromisoformat(bounds.at[t, "last"]) for t in recent)
        start = (oldest_last - timedelta(days=10)).isoformat()
        fresh = yahoo.download_prices(recent, start=start)
        stored = db.load_prices(conn, fresh.columns.tolist(), start=start)
        rebase = needs_rebase(stored, fresh)
        if rebase:
            log.info("re-downloading full history for %d tickers (dividend/split): %s",
                     len(rebase), ", ".join(rebase[:20]))
            full.extend(rebase)
            report["rebased"] = len(rebase)
        keep = [c for c in fresh.columns if c not in rebase]
        db.upsert_prices(conn, fresh[keep])
        conn.commit()
        report["failed"] += [t for t in recent if t not in fresh.columns]

    if full:
        for i in range(0, len(full), config.PRICE_BATCH):
            chunk = full[i:i + config.PRICE_BATCH]
            progress(i / len(full), f"Downloading {years}y history: {i + len(chunk)}/{len(full)} tickers")
            wide = yahoo.download_prices(chunk, start=start_full)
            db.replace_prices(conn, wide)
            conn.commit()
            report["failed"] += [t for t in chunk if t not in wide.columns]

    for t in report["failed"]:
        db.log_error(conn, t, "yfinance-prices", "no price data returned (delisted, renamed or throttled)")
    conn.commit()
    progress(1.0, "Prices up to date")
    return report
