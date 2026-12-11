"""Export the cache as static JSON for the web app (web/).

    python -m stockrank.export                       # every index with data -> web/public/data
    python -m stockrank.export -u dow30 --no-backtest
    python -m stockrank.export --fixture web/src/lib/parity.fixture.json

The browser does only the last, weight-dependent step of scoring (weighted Composite and
Potential, percentiles, blend, tiers). Everything before it (winsorizing, sector-neutral
z-scores, factor averages, the value-trap gate, coverage) is computed here by the tested Python
engine and shipped as factor scores. `--fixture` writes a parity file that the TypeScript tests
use to prove both implementations rank identically.
"""
from __future__ import annotations

import argparse
import json
import math
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd

from . import backtest, config, dataset, db, explain
from .factors import (ALL_FACTORS, COMPOSITE_FACTORS, FACTOR_LABELS, METRIC_BY_KEY, METRICS,
                      POTENTIAL_FACTORS, TIER_COLORS, TIER_CUTS, TIERS, default_weights)
from .scoring import score_universe, tier_movers

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "web" / "public" / "data"
SCHEMA = 1


# ------------------------------------------------------------------ helpers ----

def num(v, digits: int = 6):
    """JSON-safe float: NaN/inf -> None, rounded to keep files small."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return round(f, digits)


def fmt_metric(key: str, v) -> str:
    """Display text for one raw input (same rules the detail page has always used)."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    m = METRIC_BY_KEY.get(key)
    if key == "earnings_yield":
        return f"{v:.2%}" + (f" (P/E {1 / v:.1f})" if v > 0 else "")
    if key == "ebitda_ev":
        return f"{v:.2%}" + (f" (EV/EBITDA {1 / v:.1f})" if v > 0 else "")
    if m is None or m.fmt == "pct":
        return f"{v:+.1%}" if key not in ("roe", "gross_margin", "fcf_yield", "vol_1y") else f"{v:.1%}"
    return f"{v:.2f}"


def reason_body(row: pd.Series) -> str:
    """reason_line without its 'S: ' tier prefix, because the tier depends on the visitor's weights."""
    line = explain.reason_line(row)
    return line.split(": ", 1)[1] if ": " in line else line


def factor_phrases(row: pd.Series) -> dict[str, str]:
    """The phrase the explanation uses for each factor: its best input if the factor is positive,
    its worst if negative (mirrors explain.explanation's factor_detail)."""
    out = {}
    for f in ALL_FACTORS:
        score = explain._f(row.get(f))
        if math.isnan(score):
            continue
        zs = [(m.key, explain._f(row.get(f"z_{m.key}"))) for m in METRICS if m.factor == f]
        zs = [(k, z) for k, z in zs if not math.isnan(z)]
        if not zs:
            continue
        k = max(zs, key=lambda kz: kz[1])[0] if score >= 0 else min(zs, key=lambda kz: kz[1])[0]
        p = explain.phrase(k, row)
        if p:
            out[f] = p
    return out


def write_json(path: Path, obj) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    path.write_text(text, encoding="utf-8")
    return len(text)


# ------------------------------------------------------------------ exports ----

def export_meta(universes: dict[str, dict]) -> dict:
    return {
        "schema": SCHEMA,
        "generated": config.iso(),
        "disclaimer": config.DISCLAIMER,
        "minCoverage": config.MIN_COVERAGE,
        "tiers": TIERS,
        "tierCuts": TIER_CUTS,
        "tierColors": TIER_COLORS,
        "compositeFactors": COMPOSITE_FACTORS,
        "potentialFactors": POTENTIAL_FACTORS,
        "factorLabels": FACTOR_LABELS,
        "metrics": [{"key": m.key, "factor": m.factor, "score": m.score, "direction": m.direction,
                     "label": m.label, "formula": m.formula, "priceBased": m.price_based} for m in METRICS],
        "untestable": backtest.UNTESTABLE,
        "limitations": backtest.LIMITATIONS,
        "universes": [{"key": k, "label": u.label, "benchmark": u.benchmark, **universes.get(k, {"available": False})}
                      for k, u in config.UNIVERSES.items()],
    }


def export_universe(conn, universe: str, out: Path) -> dict | None:
    """Writes <u>.json (board data) and <u>.detail.json (inputs and sources). Returns a summary."""
    raw, prov = dataset.load_universe(conn, universe)
    if raw.empty:
        return None
    have = raw.drop(columns=["name", "sector", "sub_industry"], errors="ignore").notna().any().any()
    if not have:
        return None
    view = dataset.build_view(raw, default_weights())
    u = config.UNIVERSES[universe]
    updated = db.get_meta(conn, "last_refresh") or ""

    stocks, details = [], {}
    p = prov.set_index(["ticker", "metric"]) if not prov.empty else None
    for t, r in view.iterrows():
        stocks.append({
            "t": t,
            "name": r.get("name") if isinstance(r.get("name"), str) else t,
            "sector": r.get("sector") if isinstance(r.get("sector"), str) else "Unknown",
            "industry": r.get("sub_industry") if isinstance(r.get("sub_industry"), str) else None,
            "cap": num(r.get("market_cap"), 0),
            "price": num(r.get("price"), 4),
            "cov": num(r.get("coverage"), 4),
            "f": {f: num(r.get(f)) for f in ALL_FACTORS},
            "reason": reason_body(r),
            "nAnalysts": num(r.get("n_analysts"), 0),
        })
        inputs = []
        for m in METRICS:
            v = r.get(m.key)
            src, asof = None, None
            if p is not None and (t, m.key) in p.index:
                rec = p.loc[(t, m.key)]
                rec = rec.iloc[0] if isinstance(rec, pd.DataFrame) else rec
                src, asof = rec.get("source"), rec.get("asof")
            elif m.key in ("analyst_upside_adj", "value_gap") and pd.notna(v):
                src = "computed"
            inputs.append({"k": m.key, "v": num(v), "text": fmt_metric(m.key, num(v)),
                           "z": num(r.get(f"z_{m.key}"), 4), "src": src, "asof": asof})
        details[t] = {
            "why": factor_phrases(r),
            "inputs": inputs,
            "targets": {k: num(r.get(c), 4) for k, c in (("low", "target_low"), ("high", "target_high"),
                                                         ("mean", "target_mean"), ("median", "target_median"),
                                                         ("rec", "rec_mean"))},
        }

    movers, cur, prev = [], "", ""
    dates = db.tier_dates(conn, universe)
    if dates:
        cur = dates[0]
    if len(dates) >= 2:
        prev = dates[1]
        mv = tier_movers(db.load_tiers(conn, universe, prev), db.load_tiers(conn, universe, cur))
        movers = [{"t": t, "from": m["tier_from"], "to": m["tier_to"], "steps": int(m["steps"])}
                  for t, m in mv.iterrows()]

    size = write_json(out / f"{universe}.json", {
        "schema": SCHEMA, "universe": universe, "label": u.label, "benchmark": u.benchmark,
        "updated": updated, "stocks": stocks,
        "movers": {"from": prev, "to": cur, "items": movers},
    })
    size += write_json(out / f"{universe}.detail.json", details)
    return {"available": True, "updated": updated, "count": len(stocks), "bytes": size,
            "tickers": list(view.index)}


def export_prices(conn, tickers: list[str], out: Path, daily_days: int = 400) -> int:
    """One file per ticker: daily closes for the last `daily_days`, weekly before that."""
    px = db.load_prices(conn, tickers)
    n = 0
    for t in px.columns:
        s = px[t].dropna()
        if s.empty:
            continue
        cutoff = s.index.max() - pd.Timedelta(days=daily_days)
        weekly = s[s.index < cutoff].resample("W-FRI").last().dropna()
        s = pd.concat([weekly, s[s.index >= cutoff]])
        write_json(out / "prices" / f"{t.replace('/', '-')}.json",
                   {"d": [d.strftime("%Y-%m-%d") for d in s.index], "c": [round(float(v), 4) for v in s]})
        n += 1
    return n


def export_backtest(universe: str, out: Path) -> bool:
    try:
        res = backtest.run_for_universe(universe, default_weights())
    except Exception as exc:  # noqa: BLE001
        print(f"  backtest skipped for {universe}: {exc}")
        return False
    curves = (1 + res.monthly.fillna(0)).cumprod()
    stats = res.stats
    diag = res.diagnostics
    write_json(out / f"{universe}.backtest.json", {
        "universe": universe, "benchmark": res.benchmark, "stocks": res.n_stocks,
        "months": len(res.monthly),
        "start": res.monthly.index[0].strftime("%Y-%m"), "end": res.monthly.index[-1].strftime("%Y-%m"),
        "stepsDown": res.steps_down, "tierRankCorr": num(res.tier_rank_corr, 4),
        "momentumTrendCorr": num(res.momentum_trend_corr, 4), "verdict": res.verdict,
        "stats": [{"name": k, "cagr": num(r.get("CAGR"), 5), "sharpe": num(r.get("Sharpe"), 3),
                   "maxDD": num(r.get("MaxDD"), 5), "hitRate": num(r.get("HitRate"), 4),
                   "months": num(r.get("Months"), 0), "avgStocks": num(r.get("AvgStocks"), 1)}
                  for k, r in stats.iterrows()],
        "curves": {"dates": [d.strftime("%Y-%m-%d") for d in curves.index],
                   "series": {c: [num(v, 5) for v in curves[c]] for c in curves.columns}},
        "diagnostics": [{"key": k, "label": METRIC_BY_KEY[k].label if k in METRIC_BY_KEY else FACTOR_LABELS.get(k, k),
                         "ic": num(r["mean_IC"], 4), "t": num(r["IC_t"], 3),
                         "spread": num(r["Q5_minus_Q1_annual"], 4), "verdict": r["verdict"]}
                        for k, r in diag.iterrows()],
    })
    return True


def export_all(out: Path = DEFAULT_OUT, universes: list[str] | None = None, run_backtest: bool = True,
               prices: bool = True) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    summary: dict[str, dict] = {}
    with closing(db.connect()) as conn:
        tickers: set[str] = set()
        for key in universes or list(config.UNIVERSES):
            res = export_universe(conn, key, out)
            if res is None:
                print(f"{key}: no data cached, skipped")
                continue
            tickers |= set(res.pop("tickers")) | {config.UNIVERSES[key].benchmark}
            summary[key] = res
            print(f"{key}: {res['count']} stocks, {res['bytes'] / 1024:.0f} KB")
        if prices and tickers:
            print(f"prices: {export_prices(conn, sorted(tickers), out)} files")
    for key in summary:
        summary[key]["backtest"] = export_backtest(key, out) if run_backtest else (out / f"{key}.backtest.json").exists()
    write_json(out / "meta.json", export_meta(summary))
    return summary


def write_fixture(path: Path, universe: str = "dow30") -> None:
    """Factor scores plus Python's own ranking under three weight sets, for the TypeScript parity test."""
    with closing(db.connect()) as conn:
        raw, _ = dataset.load_universe(conn, universe)
    if raw.empty:
        raise SystemExit(f"no data cached for {universe}")
    weight_sets = [default_weights(),
                   {**default_weights(), "momentum": 3.0, "value": 0.0, "trend": 2.5, "upside": 0.25},
                   {**default_weights(), "quality": 2.0, "risk": 0.0, "sentiment": 0.0, "revisions": 3.0}]
    base = score_universe(raw, weight_sets[0])
    stocks = [{"t": t, "cov": num(r["coverage"], 10), "f": {f: num(r.get(f), 12) for f in ALL_FACTORS}}
              for t, r in base.sort_index().iterrows()]
    cases = []
    for w in weight_sets:
        sc = score_universe(raw.sort_index(), w)
        cases.append({"weights": w, "expected": {t: {"tier": r["tier"], "rank": num(r["rank"], 0),
                                                     "blend": num(r["blend_pct"], 10)}
                                                 for t, r in sc.iterrows()}})
    write_json(path, {"universe": universe, "stocks": stocks, "cases": cases})
    print(f"wrote {path} ({len(stocks)} stocks, {len(cases)} weight sets)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Export the cache as JSON for the web app.")
    ap.add_argument("-u", "--universe", action="append", choices=list(config.UNIVERSES),
                    help="limit to this index (repeatable); default: every index with data")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--no-backtest", action="store_true", help="skip the backtest (it takes 10-60 s per index)")
    ap.add_argument("--no-prices", action="store_true")
    ap.add_argument("--fixture", type=Path, help="write the TypeScript parity fixture to this path and exit")
    args = ap.parse_args(argv)
    if args.fixture:
        write_fixture(args.fixture)
        return 0
    export_all(args.out, args.universe, run_backtest=not args.no_backtest, prices=not args.no_prices)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
