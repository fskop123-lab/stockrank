"""SQLite cache. Every stored value keeps its source and a UTC timestamp."""
from __future__ import annotations

import math
import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from typing import Iterable

import pandas as pd

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS constituents (
    universe TEXT NOT NULL, ticker TEXT NOT NULL, name TEXT, sector TEXT, sub_industry TEXT,
    source TEXT, asof TEXT, PRIMARY KEY (universe, ticker));
CREATE TABLE IF NOT EXISTS prices (
    ticker TEXT NOT NULL, date TEXT NOT NULL, adj_close REAL NOT NULL,
    PRIMARY KEY (ticker, date)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS metrics (
    ticker TEXT NOT NULL, metric TEXT NOT NULL, value REAL NOT NULL, source TEXT NOT NULL,
    asof TEXT NOT NULL, PRIMARY KEY (ticker, metric));
CREATE TABLE IF NOT EXISTS text_fields (
    ticker TEXT NOT NULL, field TEXT NOT NULL, value TEXT, source TEXT, asof TEXT,
    PRIMARY KEY (ticker, field));
CREATE TABLE IF NOT EXISTS fetch_log (
    ticker TEXT NOT NULL, grp TEXT NOT NULL, fetched_at TEXT NOT NULL, ok INTEGER NOT NULL,
    PRIMARY KEY (ticker, grp));
CREATE TABLE IF NOT EXISTS estimate_snapshots (
    date TEXT NOT NULL, ticker TEXT NOT NULL, metric TEXT NOT NULL, value REAL NOT NULL,
    source TEXT, PRIMARY KEY (date, ticker, metric));
CREATE TABLE IF NOT EXISTS tier_history (
    universe TEXT NOT NULL, date TEXT NOT NULL, ticker TEXT NOT NULL, tier TEXT NOT NULL,
    blend_pct REAL, composite_pct REAL, potential_pct REAL,
    PRIMARY KEY (universe, date, ticker));
CREATE TABLE IF NOT EXISTS api_usage (
    api TEXT NOT NULL, day TEXT NOT NULL, calls INTEGER NOT NULL, PRIMARY KEY (api, day));
CREATE TABLE IF NOT EXISTS errors (
    ts TEXT NOT NULL, ticker TEXT, source TEXT, message TEXT);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    """Open a connection. Cheap; open one per operation or per thread."""
    path = Path(path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=60, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=60000")
    conn.executescript(SCHEMA)
    return conn


def _finite(v) -> bool:
    try:
        return v is not None and math.isfinite(float(v))
    except (TypeError, ValueError):
        return False


# ---- metrics ---------------------------------------------------------------

def upsert_metrics(conn, ticker: str, values: dict, source: str, asof: str | None = None) -> int:
    asof = asof or config.iso()
    rows = [(ticker, k, float(v), source, asof) for k, v in values.items() if _finite(v)]
    conn.executemany(
        "INSERT INTO metrics (ticker, metric, value, source, asof) VALUES (?,?,?,?,?) "
        "ON CONFLICT(ticker, metric) DO UPDATE SET value=excluded.value, "
        "source=excluded.source, asof=excluded.asof",
        rows,
    )
    return len(rows)


def upsert_text(conn, ticker: str, values: dict, source: str, asof: str | None = None) -> None:
    asof = asof or config.iso()
    rows = [(ticker, k, str(v), source, asof) for k, v in values.items() if v not in (None, "")]
    conn.executemany(
        "INSERT INTO text_fields (ticker, field, value, source, asof) VALUES (?,?,?,?,?) "
        "ON CONFLICT(ticker, field) DO UPDATE SET value=excluded.value, "
        "source=excluded.source, asof=excluded.asof",
        rows,
    )


def load_metrics(conn, tickers: Iterable[str], max_age_days: float | None = None) -> pd.DataFrame:
    """Long frame: ticker, metric, value, source, asof. Values older than the cutoff are dropped."""
    tickers = list(tickers)
    if not tickers:
        return pd.DataFrame(columns=["ticker", "metric", "value", "source", "asof"])
    max_age_days = config.MAX_VALUE_AGE_DAYS if max_age_days is None else max_age_days
    cutoff = config.iso(config.utcnow() - timedelta(days=max_age_days))
    frames = []
    for chunk in _chunks(tickers, 900):
        q = ("SELECT ticker, metric, value, source, asof FROM metrics "
             f"WHERE ticker IN ({','.join('?' * len(chunk))}) AND asof >= ?")
        frames.append(pd.read_sql_query(q, conn, params=[*chunk, cutoff]))
    return pd.concat(frames, ignore_index=True)


def load_text(conn, tickers: Iterable[str]) -> pd.DataFrame:
    tickers = list(tickers)
    frames = []
    for chunk in _chunks(tickers, 900):
        q = f"SELECT ticker, field, value FROM text_fields WHERE ticker IN ({','.join('?' * len(chunk))})"
        frames.append(pd.read_sql_query(q, conn, params=chunk))
    if not frames:
        return pd.DataFrame()
    long = pd.concat(frames, ignore_index=True)
    if long.empty:
        return pd.DataFrame(index=pd.Index([], name="ticker"))
    return long.pivot(index="ticker", columns="field", values="value")


# ---- fetch log --------------------------------------------------------------

def last_fetch(conn, ticker: str, grp: str, ok_only: bool = True) -> str | None:
    q = "SELECT fetched_at FROM fetch_log WHERE ticker=? AND grp=?" + (" AND ok=1" if ok_only else "")
    row = conn.execute(q, (ticker, grp)).fetchone()
    return row[0] if row else None


def last_fetch_map(conn, grp: str) -> dict[str, str]:
    """ticker -> last successful fetch time for one group."""
    rows = conn.execute("SELECT ticker, fetched_at FROM fetch_log WHERE grp=? AND ok=1", (grp,))
    return dict(rows.fetchall())


def mark_fetch(conn, ticker: str, grp: str, ok: bool) -> None:
    if ok:
        conn.execute(
            "INSERT INTO fetch_log (ticker, grp, fetched_at, ok) VALUES (?,?,?,1) "
            "ON CONFLICT(ticker, grp) DO UPDATE SET fetched_at=excluded.fetched_at, ok=1",
            (ticker, grp, config.iso()),
        )
    else:
        # Keep the last good timestamp so a failure doesn't hide that data is old.
        conn.execute(
            "INSERT INTO fetch_log (ticker, grp, fetched_at, ok) VALUES (?,?,?,0) "
            "ON CONFLICT(ticker, grp) DO NOTHING",
            (ticker, grp, config.iso()),
        )


def log_error(conn, ticker: str | None, source: str, message: str) -> None:
    conn.execute("INSERT INTO errors (ts, ticker, source, message) VALUES (?,?,?,?)",
                 (config.iso(), ticker, source, str(message)[:500]))


def recent_errors(conn, limit: int = 200) -> pd.DataFrame:
    return pd.read_sql_query(
        "SELECT ts, ticker, source, message FROM errors ORDER BY ts DESC LIMIT ?", conn, params=[limit])


# ---- constituents -----------------------------------------------------------

def save_constituents(conn, universe: str, df: pd.DataFrame, source: str) -> None:
    asof = config.iso()
    conn.execute("DELETE FROM constituents WHERE universe=?", (universe,))
    conn.executemany(
        "INSERT INTO constituents (universe, ticker, name, sector, sub_industry, source, asof) "
        "VALUES (?,?,?,?,?,?,?)",
        [(universe, r.ticker, r.name, r.sector, r.sub_industry, source, asof)
         for r in df.itertuples(index=False)],
    )


def load_constituents(conn, universe: str | None = None) -> pd.DataFrame:
    if universe:
        return pd.read_sql_query("SELECT * FROM constituents WHERE universe=? ORDER BY ticker",
                                 conn, params=[universe])
    return pd.read_sql_query("SELECT * FROM constituents ORDER BY universe, ticker", conn)


# ---- prices -----------------------------------------------------------------

def price_bounds(conn) -> pd.DataFrame:
    return pd.read_sql_query(
        "SELECT ticker, MIN(date) AS first, MAX(date) AS last, COUNT(*) AS n FROM prices GROUP BY ticker",
        conn).set_index("ticker")


def upsert_prices(conn, wide: pd.DataFrame) -> int:
    """wide: index = dates, columns = tickers, values = adjusted close."""
    if wide.empty:
        return 0
    long = wide.stack().dropna()
    long = long[long > 0]
    rows = [(t, d.strftime("%Y-%m-%d"), float(v)) for (d, t), v in long.items()]
    conn.executemany(
        "INSERT INTO prices (ticker, date, adj_close) VALUES (?,?,?) "
        "ON CONFLICT(ticker, date) DO UPDATE SET adj_close=excluded.adj_close",
        rows,
    )
    return len(rows)


def replace_prices(conn, wide: pd.DataFrame) -> int:
    tickers = [t for t in wide.columns if wide[t].notna().any()]
    conn.executemany("DELETE FROM prices WHERE ticker=?", [(t,) for t in tickers])
    return upsert_prices(conn, wide[tickers])


def load_prices(conn, tickers: Iterable[str], start: str | None = None) -> pd.DataFrame:
    """Wide frame of adjusted closes, index = DatetimeIndex, columns = tickers."""
    tickers = list(dict.fromkeys(tickers))
    frames = []
    for chunk in _chunks(tickers, 900):
        q = f"SELECT ticker, date, adj_close FROM prices WHERE ticker IN ({','.join('?' * len(chunk))})"
        params = list(chunk)
        if start:
            q += " AND date >= ?"
            params.append(start)
        frames.append(pd.read_sql_query(q, conn, params=params))
    if not frames or all(f.empty for f in frames):
        return pd.DataFrame(index=pd.DatetimeIndex([]), columns=tickers, dtype=float)
    long = pd.concat(frames, ignore_index=True)
    wide = long.pivot(index="date", columns="ticker", values="adj_close")
    wide.index = pd.to_datetime(wide.index)
    wide.columns.name = None
    return wide.sort_index().reindex(columns=[t for t in tickers if t in wide.columns])


# ---- snapshots, tiers, usage, meta ------------------------------------------

def save_snapshot(conn, date: str, ticker: str, values: dict, source: str) -> None:
    conn.executemany(
        "INSERT OR REPLACE INTO estimate_snapshots (date, ticker, metric, value, source) VALUES (?,?,?,?,?)",
        [(date, ticker, k, float(v), source) for k, v in values.items() if _finite(v)],
    )


def snapshot_value_before(conn, ticker: str, metric: str, on_or_before: str) -> tuple[str, float] | None:
    row = conn.execute(
        "SELECT date, value FROM estimate_snapshots WHERE ticker=? AND metric=? AND date<=? "
        "ORDER BY date DESC LIMIT 1", (ticker, metric, on_or_before)).fetchone()
    return (row[0], row[1]) if row else None


def save_tiers(conn, universe: str, date: str, scored: pd.DataFrame) -> None:
    conn.execute("DELETE FROM tier_history WHERE universe=? AND date=?", (universe, date))
    conn.executemany(
        "INSERT INTO tier_history (universe, date, ticker, tier, blend_pct, composite_pct, potential_pct) "
        "VALUES (?,?,?,?,?,?,?)",
        [(universe, date, t, r.tier, _nan_none(r.blend_pct), _nan_none(r.composite_pct),
          _nan_none(r.potential_pct)) for t, r in scored.iterrows()],
    )


def tier_dates(conn, universe: str) -> list[str]:
    rows = conn.execute("SELECT DISTINCT date FROM tier_history WHERE universe=? ORDER BY date DESC",
                        (universe,)).fetchall()
    return [r[0] for r in rows]


def load_tiers(conn, universe: str, date: str) -> pd.DataFrame:
    return pd.read_sql_query("SELECT * FROM tier_history WHERE universe=? AND date=?",
                             conn, params=[universe, date]).set_index("ticker")


def api_calls_today(conn, api: str, day: str) -> int:
    row = conn.execute("SELECT calls FROM api_usage WHERE api=? AND day=?", (api, day)).fetchone()
    return row[0] if row else 0


def add_api_call(conn, api: str, day: str, n: int = 1) -> None:
    conn.execute("INSERT INTO api_usage (api, day, calls) VALUES (?,?,?) "
                 "ON CONFLICT(api, day) DO UPDATE SET calls = calls + excluded.calls", (api, day, n))
    conn.commit()


def set_meta(conn, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?,?)", (key, value))
    conn.commit()


def get_meta(conn, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def _nan_none(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)


def _chunks(items: list, size: int):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def db_has_data(path: Path | str | None = None) -> bool:
    path = Path(path or config.DB_PATH)
    if not path.exists():
        return False
    with closing(connect(path)) as conn:
        return conn.execute("SELECT COUNT(*) FROM metrics").fetchone()[0] > 0
