"""Daily refresh job. Run after the US close:

    python -m stockrank.refresh                 # all four indexes
    python -m stockrank.refresh -u dow30        # one index
    python -m stockrank.refresh -u sp500 --force

Order: constituents → prices → price metrics → per-ticker fundamentals (yfinance, with Finnhub
running in parallel under its own throttle) → FMP fallback → daily snapshots → tier history.
Broken or delisted tickers are logged to the `errors` table and skipped.
"""
from __future__ import annotations

import argparse
import logging
import math
import os
import sys
import threading
import time
from contextlib import closing, contextmanager
from datetime import date, timedelta
from typing import Callable

import pandas as pd

from . import config, dataset, db, metrics, prices, universe
from .metrics import BENCH_DEPENDENT
from .ratelimit import BudgetExhausted, is_rate_limit
from .scoring import score_universe
from .sources import yahoo
from .sources.finnhub import FinnhubClient
from .sources.fmp import FMPClient

log = logging.getLogger("stockrank.refresh")
Progress = Callable[[float, str], None]

CORE_FUNDAMENTALS = ["earnings_yield", "ebitda_ev", "fcf_yield", "roe", "gross_margin", "debt_to_equity",
                     "market_cap"]
CORE_FINANCIALS = ["earnings_yield", "fcf_yield", "roe", "market_cap"]  # banks lack the others
SNAPSHOT_FIELDS = ["eps_fy0", "eps_fy1", "target_mean", "rec_mean", "n_analysts", "price"]


class RefreshLocked(RuntimeError):
    pass


def setup_logging() -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("stockrank")
    if root.handlers:
        return
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    for h in (logging.StreamHandler(sys.stdout), logging.FileHandler(config.LOG_PATH, encoding="utf-8")):
        h.setFormatter(fmt)
        root.addHandler(h)
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)  # it logs every missing ticker loudly


@contextmanager
def refresh_lock(max_age_hours: float = 4.0):
    path = config.LOCK_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and time.time() - path.stat().st_mtime < max_age_hours * 3600:
        raise RefreshLocked(f"another refresh is running (lock file {path}); delete it if that's wrong")
    path.write_text(str(os.getpid()))
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


# ---- steps ------------------------------------------------------------------

def update_constituents(conn, universes: list[str]) -> dict[str, pd.DataFrame]:
    out = {}
    for u in universes:
        try:
            df = universe.fetch_constituents(u)
            db.save_constituents(conn, u, df, "wikipedia")
            conn.commit()
        except Exception as exc:  # noqa: BLE001
            db.log_error(conn, None, f"wikipedia-{u}", repr(exc))
            log.error("%s constituents failed (%s); using cached list", u, exc)
        cached = db.load_constituents(conn, u)
        if cached.empty:
            log.error("%s: no constituents available, skipping", u)
            continue
        out[u] = cached
    fill_missing_sectors(conn, list(out))
    return {u: db.load_constituents(conn, u) for u in out}


def fill_missing_sectors(conn, universes: list[str]) -> None:
    allc = db.load_constituents(conn)
    known = allc[allc["sector"].notna() & ~allc["sector"].isin(["None", "nan", "", "Unknown"])]
    gics = dict(zip(known["ticker"], known["sector"]))
    text = db.load_text(conn, allc["ticker"].unique())
    ysec = text["yahoo_sector"].dropna().to_dict() if "yahoo_sector" in text else {}
    for u in universes:
        df = db.load_constituents(conn, u)
        if df.empty:
            continue
        filled = universe.fill_sectors(df[["ticker", "name", "sector", "sub_industry"]], gics, ysec)
        db.save_constituents(conn, u, filled, df["source"].iloc[0] or "wikipedia")
    conn.commit()


def compute_price_metrics(conn, cons: dict[str, pd.DataFrame]) -> int:
    groups: dict[str, set[str]] = {}
    for u, df in cons.items():
        groups.setdefault(config.UNIVERSES[u].benchmark, set()).update(df["ticker"])
    tickers = sorted(set().union(*groups.values())) if groups else []
    start = (date.today() - timedelta(days=420)).isoformat()
    px = db.load_prices(conn, tickers + config.BENCHMARKS, start=start)
    n = 0
    asof = config.iso()
    for bench, ts in groups.items():
        if bench not in px:
            log.error("benchmark %s has no prices; skipping its relative metrics", bench)
            continue
        cols = [t for t in ts if t in px.columns]
        pm = metrics.price_metrics(px[cols], px[bench])
        for t, row in pm.iterrows():
            vals = {(f"{k}@{bench}" if k in BENCH_DEPENDENT else k): v for k, v in row.items()}
            n += db.upsert_metrics(conn, t, vals, f"computed from yfinance prices vs {bench}", asof)
    conn.commit()
    return n


def _run_group(conn, ticker: str, grp: str, fn, source: str) -> dict:
    """Run one fetch, store results with provenance, record success or failure."""
    try:
        result = fn()
        notes = {}
        if isinstance(result, tuple):
            values, second = result
            if grp == "yf_info":
                db.upsert_text(conn, ticker, second, source)
            else:
                notes = second
        else:
            values = result
        for key, value in values.items():
            db.upsert_metrics(conn, ticker, {key: value}, notes.get(key, source))
        db.mark_fetch(conn, ticker, grp, True)
        conn.commit()
        return values
    except Exception as exc:
        db.log_error(conn, ticker, f"{source}:{grp}", repr(exc))
        db.mark_fetch(conn, ticker, grp, False)
        conn.commit()
        raise


def _snapshot(conn, ticker: str, values: dict, day: str) -> None:
    snap = {k: values[k] for k in SNAPSHOT_FIELDS if k in values}
    if snap:
        db.save_snapshot(conn, day, ticker, snap, "yfinance")
    # Yahoo's EPS trend usually carries its own history; our snapshots are the backup.
    if "eps_fy1" in values:
        for days, key in ((30, "eps_rev_30d"), (90, "eps_rev_90d")):
            if key in values:
                continue
            ref_day = (date.fromisoformat(day) - timedelta(days=days)).isoformat()
            old = db.snapshot_value_before(conn, ticker, "eps_fy1", ref_day)
            if old and (date.fromisoformat(day) - date.fromisoformat(old[0])).days <= days + 10:
                rev = metrics.pct_change(values["eps_fy1"], old[1])
                if not math.isnan(rev):
                    db.upsert_metrics(conn, ticker, {key: rev}, f"own snapshots ({old[0]} → {day})")
    conn.commit()


def fetch_fundamentals(conn, tickers: list[str], force: bool, progress: Progress) -> dict:
    fh_key = config.get_secret("FINNHUB_API_KEY")
    fh = FinnhubClient(fh_key) if fh_key else None
    if not fh:
        log.warning("FINNHUB_API_KEY not set: using Yahoo for ratings trend and EPS surprises; "
                    "earnings variability and growth acceleration will be missing")

    yf_groups = {
        "yf_info": (config.GROUP_TTL["yf_info"], yahoo.fetch_info),
        "yf_trend": (config.GROUP_TTL["yf_trend"], yahoo.fetch_trend),
        "yf_statements": (config.GROUP_TTL["yf_statements"], yahoo.fetch_statements),
    }
    if not fh:
        yf_groups["yf_reco"] = (7, yahoo.fetch_recommendations)
        yf_groups["yf_earnings"] = (7, yahoo.fetch_earnings_history)

    def todo_for(groups: dict) -> list[tuple[str, str]]:
        last = {g: db.last_fetch_map(conn, g) for g in groups}
        return [(t, g) for t in tickers for g in groups
                if force or config.is_stale(last[g].get(t), groups[g][0])]

    yf_todo = todo_for(yf_groups)
    fh_groups = {"fh_reco": config.GROUP_TTL["fh_reco"], "fh_earnings": config.GROUP_TTL["fh_earnings"],
                 "fh_metric": config.GROUP_TTL["fh_metric"]}
    fh_todo = todo_for({g: (ttl, None) for g, ttl in fh_groups.items()}) if fh else []
    total = max(1, len(yf_todo) + len(fh_todo))
    counts = {"yf": 0, "fh": 0, "yf_err": 0, "fh_err": 0}
    stop_fh = threading.Event()

    def finnhub_worker():
        fconn = db.connect()
        calls = {"fh_reco": fh.recommendation_trend, "fh_earnings": fh.earnings_surprise,
                 "fh_metric": fh.basic_financials}
        try:
            for t, g in fh_todo:
                if stop_fh.is_set():
                    break
                try:
                    _run_group(fconn, t, g, lambda: calls[g](t), "finnhub")
                except Exception as exc:  # noqa: BLE001
                    counts["fh_err"] += 1
                    log.debug("finnhub %s %s failed: %s", g, t, exc)
                counts["fh"] += 1
        finally:
            fconn.close()

    worker = threading.Thread(target=finnhub_worker, daemon=True) if fh_todo else None
    if worker:
        worker.start()

    day = config.market_date()
    by_ticker: dict[str, list[str]] = {}
    for t, g in yf_todo:
        by_ticker.setdefault(t, []).append(g)
    consecutive_limits, paused = 0, False
    for i, (t, groups) in enumerate(by_ticker.items()):
        collected: dict = {}
        for g in groups:
            ttl, fn = yf_groups[g]
            try:
                collected.update(_run_group(conn, t, g, lambda fn=fn: fn(t), "yfinance"))
                consecutive_limits = 0
            except Exception as exc:  # noqa: BLE001
                counts["yf_err"] += 1
                consecutive_limits = consecutive_limits + 1 if is_rate_limit(exc) else 0
                log.info("yfinance %s %s skipped: %s", g, t, str(exc)[:120])
            counts["yf"] += 1
            time.sleep(config.YF_DELAY)
        if collected:
            _snapshot(conn, t, collected, day)
        if consecutive_limits >= 5:
            if paused:
                log.error("Yahoo keeps rate-limiting; stopping Yahoo fetches for this run")
                break
            log.warning("Yahoo is rate-limiting; pausing 5 minutes")
            progress((counts["yf"] + counts["fh"]) / total, "Yahoo is rate-limiting; pausing 5 minutes")
            time.sleep(300)
            paused, consecutive_limits = True, 0
        progress((counts["yf"] + counts["fh"]) / total, f"Fundamentals: {t} ({i + 1}/{len(by_ticker)})")

    while worker and worker.is_alive():
        progress((counts["yf"] + counts["fh"]) / total,
                 f"Finnhub (60 calls/min limit): {counts['fh']}/{len(fh_todo)}")
        worker.join(timeout=2.0)
    derive_fcf_yield(conn, tickers)
    return {"yahoo_requests": counts["yf"], "yahoo_errors": counts["yf_err"],
            "finnhub_requests": counts["fh"], "finnhub_errors": counts["fh_err"]}


def derive_fcf_yield(conn, tickers: list[str]) -> None:
    """fcf_yield = TTM free cash flow (cash-flow statement) / market cap."""
    long = db.load_metrics(conn, tickers)
    wide = long[long["metric"].isin(["fcf_ttm", "market_cap"])].pivot(
        index="ticker", columns="metric", values="value") if not long.empty else pd.DataFrame()
    if {"fcf_ttm", "market_cap"} - set(wide.columns):
        return
    for t, r in wide.dropna().iterrows():
        if r["market_cap"] > 0:
            db.upsert_metrics(conn, t, {"fcf_yield": r["fcf_ttm"] / r["market_cap"]},
                              "yfinance (TTM free cash flow ÷ market cap)")
    conn.commit()


def fmp_fallback(conn, cons: dict[str, pd.DataFrame], tickers: list[str]) -> dict:
    key = config.get_secret("FMP_API_KEY")
    if not key:
        return {"fmp_calls": 0, "note": "FMP_API_KEY not set"}
    client = FMPClient(key)
    sector = {}
    for df in cons.values():
        sector.update(dict(zip(df["ticker"], df["sector"])))
    long = db.load_metrics(conn, tickers)
    have = long.groupby("ticker")["metric"].apply(set).to_dict() if not long.empty else {}
    last = db.last_fetch_map(conn, "fmp")
    candidates = []
    for t in tickers:
        core = CORE_FINANCIALS if sector.get(t) == "Financials" else CORE_FUNDAMENTALS
        missing = [m for m in core if m not in have.get(t, set())]
        if len(missing) >= 2 and config.is_stale(last.get(t), config.FMP_RETRY_DAYS):
            candidates.append(t)
    used = 0
    for t in candidates:
        if client.remaining() < 2:
            log.info("FMP budget reached; %d fallback candidates left for tomorrow", len(candidates) - used)
            break
        try:
            values = client.fundamentals(t)
            fill = {k: v for k, v in values.items() if k not in have.get(t, set())}
            notes = {"earnings_yield": "fmp (trailing E/P, not forward)"}
            for k, v in fill.items():
                db.upsert_metrics(conn, t, {k: v}, notes.get(k, "fmp"))
        except BudgetExhausted:
            break
        except Exception as exc:  # noqa: BLE001
            db.log_error(conn, t, "fmp", repr(exc))
        db.mark_fetch(conn, t, "fmp", True)  # attempt recorded either way: retry in a week
        conn.commit()
        used += 1
    return {"fmp_candidates": len(candidates), "fmp_tickers_tried": used,
            "fmp_calls_left_today": client.remaining()}


def save_tier_snapshots(conn, universes: list[str]) -> None:
    day = config.market_date()
    for u in universes:
        raw, _ = dataset.load_universe(conn, u)
        if raw.empty:
            continue
        scored = score_universe(raw)
        db.save_tiers(conn, u, day, scored)
    conn.commit()


# ---- entry point ------------------------------------------------------------

def refresh(universes: list[str] | None = None, progress: Progress | None = None, force: bool = False,
            limit: int | None = None) -> dict:
    setup_logging()
    universes = universes or list(config.UNIVERSES)
    progress = progress or (lambda f, m: log.info("[%3.0f%%] %s", f * 100, m))
    t0 = time.time()
    with refresh_lock(), closing(db.connect()) as conn:
        progress(0.0, "Loading index constituents from Wikipedia")
        cons = update_constituents(conn, universes)
        if limit:
            for u in cons:
                cons[u] = cons[u].head(limit)
        tickers = sorted(set().union(*[set(df["ticker"]) for df in cons.values()])) if cons else []
        report: dict = {"universes": list(cons), "tickers": len(tickers)}

        report["prices"] = prices.update_prices(
            conn, tickers + config.BENCHMARKS, progress=lambda f, m: progress(0.02 + 0.18 * f, m))
        progress(0.20, "Computing momentum, risk and trend from prices")
        compute_price_metrics(conn, cons)

        report.update(fetch_fundamentals(conn, tickers, force,
                                         lambda f, m: progress(0.22 + 0.70 * f, m)))
        progress(0.93, "FMP fallback for missing fundamentals")
        report.update(fmp_fallback(conn, cons, tickers))
        fill_missing_sectors(conn, list(cons))
        progress(0.97, "Saving tier snapshot")
        save_tier_snapshots(conn, list(cons))
        db.set_meta(conn, "last_refresh", config.iso())
        db.set_meta(conn, "last_refresh_universes", ",".join(cons))
        report["seconds"] = round(time.time() - t0)
        progress(1.0, f"Done in {report['seconds']}s")
        log.info("refresh report: %s", report)
        return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Refresh the stock ranking cache.")
    p.add_argument("-u", "--universe", action="append", choices=list(config.UNIVERSES),
                   help="index to refresh (repeatable). Default: all four.")
    p.add_argument("--force", action="store_true", help="refetch every data group, ignoring cache age")
    p.add_argument("--limit", type=int, help="only the first N tickers of each index (for testing)")
    p.add_argument("--vacuum", action="store_true", help="compact the database afterwards")
    args = p.parse_args(argv)
    try:
        refresh(args.universe, force=args.force, limit=args.limit)
    except RefreshLocked as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.vacuum:
        with closing(db.connect()) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.execute("VACUUM")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
