"""Read the cache into analysis-ready frames for one index."""
from __future__ import annotations

import pandas as pd

from . import config, db, explain
from .factors import METRICS, SUPPORT_FIELDS
from .metrics import BENCH_DEPENDENT
from .scoring import score_universe

# Secondary sources used only when the primary has no value for that ticker.
FALLBACK_KEYS = {"rev_cagr_3y_fh": "rev_cagr_3y", "eps_cagr_3y_fh": "eps_cagr_3y"}
WANTED = {m.key for m in METRICS} | set(SUPPORT_FIELDS)


def resolve_metrics(long: pd.DataFrame, benchmark: str) -> pd.DataFrame:
    """Pick benchmark-specific values (name@BENCH) and apply secondary-source fallbacks."""
    long = long.copy()
    at = long["metric"].str.contains("@", regex=False)
    bench_rows = long[at]
    bench_rows = bench_rows[bench_rows["metric"].str.endswith(f"@{benchmark}")].copy()
    bench_rows["metric"] = bench_rows["metric"].str.split("@").str[0]
    long = pd.concat([long[~at], bench_rows], ignore_index=True)

    for secondary, primary in FALLBACK_KEYS.items():
        have = set(long.loc[long["metric"] == primary, "ticker"])
        fb = long[(long["metric"] == secondary) & ~long["ticker"].isin(have)].copy()
        fb["metric"] = primary
        long = pd.concat([long[long["metric"] != secondary], fb], ignore_index=True)
    return long[long["metric"].isin(WANTED)]


def load_universe(conn, universe: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Returns (raw, provenance).

    raw: index = ticker; name, sector, sub_industry, market_cap ... and every raw metric.
    provenance: long frame ticker, metric, value, source, asof.
    """
    cons = db.load_constituents(conn, universe)
    if cons.empty:
        return pd.DataFrame(), pd.DataFrame()
    bench = config.UNIVERSES[universe].benchmark
    long = resolve_metrics(db.load_metrics(conn, cons["ticker"]), bench)
    values = (long.pivot(index="ticker", columns="metric", values="value")
              if not long.empty else pd.DataFrame())
    base = cons.set_index("ticker")[["name", "sector", "sub_industry"]]
    raw = base.join(values, how="left")
    text = db.load_text(conn, cons["ticker"])
    if "name" in text:
        raw["name"] = raw["name"].fillna(text["name"])
    for b in BENCH_DEPENDENT:
        if b not in raw:
            raw[b] = float("nan")
    return raw, long


def build_view(raw: pd.DataFrame, weights: dict | None = None) -> pd.DataFrame:
    """Scores + raw inputs + one-line reason, sorted by rank."""
    if raw.empty:
        return pd.DataFrame()
    scored = score_universe(raw, weights)
    extra = [c for c in raw.columns if c not in scored.columns]
    view = scored.join(raw[extra])
    view["reason"] = [explain.reason_line(r) for _, r in view.iterrows()]
    return view
