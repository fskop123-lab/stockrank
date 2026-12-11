"""Monthly-rebalanced backtest of the tiers, using only the factors that can be tested honestly.

    python -m stockrank.backtest -u sp500

What is tested: momentum (12-1, vs 200-day), risk (volatility, beta, drawdown vs benchmark) and
trend (50/200-day confirmation, 6-month relative strength). Each month-end these are computed
from prices up to that day only, scored exactly like the live model, cut into S-F tiers, and each
tier is held equal-weight for the next month.

What is not tested, and why: see UNTESTABLE below.
"""
from __future__ import annotations

import argparse
import math
import warnings
from contextlib import closing
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import config, db
from .factors import METRIC_BY_KEY, METRICS, TIERS
from .metrics import price_metrics
from .scoring import score_universe

PRICE_KEYS = [m.key for m in METRICS if m.price_based]
TESTED_FACTORS = sorted({m.factor for m in METRICS if m.price_based})

UNTESTABLE = {
    "Value": "Free fundamentals are today's numbers (often restated) with no filing dates, so any past "
             "P/E would use information that wasn't public yet (look-ahead bias).",
    "Quality": "Same problem: ROE, margins and debt are current values, not what was reported at the time.",
    "Growth": "Same problem, and yfinance keeps only ~4 years of annual statements.",
    "Analyst upside": "No free source keeps a history of price targets.",
    "Analyst sentiment": "Yahoo/Finnhub keep only a few months of rating history.",
    "Earnings revisions": "Estimate history exists only for the last 90 days (plus our own snapshots, "
                          "which start the day you install the app).",
    "Growth acceleration": "Finnhub's quarterly series has history but no report dates; using it would "
                           "assume results were known on the quarter-end date (they arrive 4-8 weeks later).",
    "Valuation gap": "Depends on forward P/E and Quality, both untestable.",
}

LIMITATIONS = [
    "Survivorship bias: the stock list is today's index. Companies that were dropped, went bankrupt "
    "or were acquired are missing from the past, which inflates every tier's returns, the bottom tiers most.",
    "Only price-based factors are tested (momentum, risk, trend). The full live model, which adds "
    "fundamentals and analyst data, is untested; see the list of untestable factors.",
    "Look-ahead in sectors: stocks are grouped by today's GICS sector, not the sector at the time.",
    "No trading costs, taxes or slippage; trades happen at the month-end close used to compute the signal.",
    "Analyst-target optimism isn't measured here because targets can't be backtested; expect live "
    "analyst-upside numbers to overstate realistic returns.",
    "Sharpe ratios use a 0% risk-free rate.",
]


@dataclass
class BacktestResult:
    monthly: pd.DataFrame                  # month-end -> return per tier + Benchmark
    stats: pd.DataFrame                    # tier -> CAGR, Sharpe, MaxDD, HitRate, AvgStocks
    diagnostics: pd.DataFrame              # input -> mean IC, IC t-stat, Q5-Q1 spread, verdict
    steps_down: bool
    tier_rank_corr: float                  # Spearman(tier order, CAGR); -1 = perfect staircase
    momentum_trend_corr: float             # average cross-sectional correlation, the double count
    verdict: str
    universe: str = ""
    benchmark: str = ""
    n_stocks: int = 0
    notes: list[str] = field(default_factory=list)


def spearman(a: pd.Series, b: pd.Series) -> float:
    both = pd.concat([a, b], axis=1).dropna()
    if len(both) < 5:
        return math.nan
    r = both.iloc[:, 0].rank().corr(both.iloc[:, 1].rank())
    return float(r) if pd.notna(r) else math.nan


def signal_quality(signals: pd.DataFrame, fwd: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Per signal column: Spearman rank IC with next-period return, and top-minus-bottom quintile return.

    Pairwise-complete, vectorised over columns.
    """
    ok = fwd.notna()
    signals, fwd = signals[ok], fwd[ok]
    have = signals.notna()
    n = have.sum()
    r_sig = signals.rank()
    # Rank the returns separately within each column's non-missing rows.
    r_fwd = pd.DataFrame({c: fwd.where(have[c]).rank() for c in signals.columns})
    ic = r_sig.corrwith(r_fwd).where(n >= 5)
    q = signals.rank(pct=True)
    f = fwd.to_numpy()[:, None]
    top = np.where(q.to_numpy() > 0.8, f, np.nan)
    bottom = np.where(q.to_numpy() <= 0.2, f, np.nan)
    with np.errstate(invalid="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        spread = pd.Series(np.nanmean(top, axis=0) - np.nanmean(bottom, axis=0), index=signals.columns)
    return ic, spread.where(n >= 20)


def perf_stats(r: pd.Series, bench: pd.Series | None = None) -> dict:
    r = r.dropna()
    if r.empty:
        return {"CAGR": np.nan, "Sharpe": np.nan, "MaxDD": np.nan, "HitRate": np.nan, "Months": 0}
    growth = float((1 + r).prod())
    cagr = growth ** (12 / len(r)) - 1 if growth > 0 else -1.0
    sd = r.std()
    sharpe = r.mean() / sd * math.sqrt(12) if sd and sd > 0 else np.nan
    curve = pd.concat([pd.Series([1.0]), (1 + r).cumprod()], ignore_index=True)
    mdd = float((curve / curve.cummax() - 1).min())
    hit = float((r > bench.reindex(r.index)).mean()) if bench is not None else np.nan
    return {"CAGR": cagr, "Sharpe": sharpe, "MaxDD": mdd, "HitRate": hit, "Months": len(r)}


def month_end_dates(index: pd.DatetimeIndex) -> list[pd.Timestamp]:
    s = index.to_series()
    ends = list(s.groupby(index.to_period("M")).last())
    # Drop a final, unfinished month.
    if ends and ends[-1] + pd.offsets.BMonthEnd(0) != ends[-1]:
        ends = ends[:-1]
    return ends


def run_backtest(px: pd.DataFrame, bench: pd.Series, sectors: pd.Series,
                 weights: dict | None = None, min_history: int = 253) -> BacktestResult:
    """Pure function: prices in, results out. px = daily adjusted closes (dates x tickers)."""
    px = px.sort_index().ffill(limit=5)
    bench = bench.reindex(px.index).ffill(limit=5)
    ends = month_end_dates(px.index)
    pos = {d: i for i, d in enumerate(px.index)}
    ends = [d for d in ends if pos[d] >= min_history - 1]

    tier_rows, ic_rows, spread_rows, counts, mt_corr = [], [], [], [], []
    for t0, t1 in zip(ends[:-1], ends[1:]):
        i0 = pos[t0]
        window = px.iloc[max(0, i0 - 260):i0 + 1]
        bwin = bench.iloc[max(0, i0 - 260):i0 + 1]
        pm = price_metrics(window, bwin)
        raw = pm.copy()
        raw["sector"] = sectors.reindex(raw.index).fillna("Unknown")
        sc = score_universe(raw, weights, metric_keys=PRICE_KEYS)
        fwd = px.loc[t1] / px.loc[t0] - 1.0
        fwd = fwd.where(px.loc[t0].notna())
        b_ret = bench.loc[t1] / bench.loc[t0] - 1.0

        rated = sc[sc["tier"].isin(TIERS)]
        g = fwd.reindex(rated.index).groupby(rated["tier"])
        row = g.mean().reindex(TIERS)
        row["Benchmark"] = b_ret
        row.name = t1
        tier_rows.append(row)
        counts.append(rated["tier"].value_counts().reindex(TIERS))

        signals = pd.DataFrame({k: sc[f"z_{k}"] for k in PRICE_KEYS}
                               | {f: sc[f] for f in TESTED_FACTORS + ["composite", "potential", "blend_pct"]
                                  if f in sc})
        ic, spreads = signal_quality(signals, fwd.reindex(signals.index))
        ic_rows.append(ic.rename(t1))
        spread_rows.append(spreads.rename(t1))
        if "momentum" in sc and "trend" in sc:
            mt_corr.append(sc["momentum"].corr(sc["trend"]))

    if not tier_rows:
        raise ValueError("not enough price history for a backtest (need 13+ months)")

    monthly = pd.DataFrame(tier_rows)
    stats = pd.DataFrame({c: perf_stats(monthly[c], None if c == "Benchmark" else monthly["Benchmark"])
                          for c in monthly.columns}).T
    stats["AvgStocks"] = pd.DataFrame(counts).mean().reindex(stats.index)

    ics, spreads = pd.DataFrame(ic_rows), pd.DataFrame(spread_rows)
    diag = pd.DataFrame({
        "mean_IC": ics.mean(),
        "IC_t": ics.mean() / ics.std() * np.sqrt(ics.count()),
        "Q5_minus_Q1_annual": spreads.mean() * 12,
        "months": ics.count(),
    })
    diag["verdict"] = [_verdict(t) for t in diag["IC_t"]]

    cagr = stats.loc[TIERS, "CAGR"]
    tier_corr = spearman(pd.Series(range(len(TIERS)), index=TIERS, dtype=float), cagr)
    steps_down = bool(cagr.notna().all() and cagr["S"] > cagr["F"] and tier_corr <= -0.8)
    mtc = float(np.nanmean(mt_corr)) if mt_corr else math.nan
    return BacktestResult(monthly, stats, diag, steps_down, tier_corr, mtc,
                          _summary(stats, diag, steps_down, tier_corr, mtc), n_stocks=px.shape[1])


def _verdict(t: float) -> str:
    if not np.isfinite(t):
        return "not enough data"
    if t >= 2:
        return "useful"
    if t >= 1:
        return "weak"
    if t > -1:
        return "noise"
    return "works backwards"


def _summary(stats, diag, steps_down, tier_corr, mtc) -> str:
    cagr = stats.loc[TIERS, "CAGR"]
    path = " → ".join(f"{t} {cagr[t]:+.1%}" for t in TIERS)
    lines = [f"Annual returns by tier: {path} (benchmark {stats.loc['Benchmark', 'CAGR']:+.1%})."]
    if steps_down:
        lines.append(f"Returns step down from S to F (rank correlation {tier_corr:.2f}; -1 is a perfect staircase).")
    else:
        lines.append(f"Returns do NOT step down cleanly from S to F (rank correlation {tier_corr:.2f}).")
    inputs = diag.loc[[k for k in PRICE_KEYS if k in diag.index]]
    bad = inputs[inputs["verdict"].isin(["noise", "works backwards"])]
    if not bad.empty:
        names = ", ".join(f"{METRIC_BY_KEY[k].label.lower()} ({v}, IC t={t:.1f})"
                          for k, v, t in zip(bad.index, bad["verdict"], bad["IC_t"]))
        lines.append(f"Inputs adding noise over this period: {names}. Consider lowering their factor weights.")
    elif not steps_down:
        lines.append("No single input is clearly noise; the tier spread is too small relative to monthly volatility.")
    if np.isfinite(mtc):
        lines.append(f"Momentum and Trend scores correlate {mtc:.2f} across stocks on average: "
                     "the blend counts the same signal twice.")
    return " ".join(lines)


def run_for_universe(universe: str, weights: dict | None = None, years: int | None = None,
                     conn=None) -> BacktestResult:
    own = conn is None
    conn = conn or db.connect()
    try:
        cons = db.load_constituents(conn, universe)
        if cons.empty:
            raise ValueError(f"no constituents cached for {universe}; run a refresh first")
        bench_t = config.UNIVERSES[universe].benchmark
        start = None
        if years:
            start = (pd.Timestamp.today() - pd.DateOffset(years=years, days=400)).strftime("%Y-%m-%d")
        px = db.load_prices(conn, list(cons["ticker"]) + [bench_t], start=start)
    finally:
        if own:
            conn.close()
    if bench_t not in px:
        raise ValueError(f"no prices for benchmark {bench_t}")
    sectors = cons.set_index("ticker")["sector"]
    bench = px.pop(bench_t)
    res = run_backtest(px, bench, sectors, weights)
    res.universe, res.benchmark = universe, bench_t
    return res


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Backtest the price-based part of the tier model.")
    p.add_argument("-u", "--universe", default="sp500", choices=list(config.UNIVERSES))
    p.add_argument("--years", type=int, default=None, help="limit to the last N years")
    args = p.parse_args(argv)
    res = run_for_universe(args.universe, years=args.years)
    pd.set_option("display.width", 160)
    print(f"\nBacktest: {config.UNIVERSES[args.universe].label} vs {res.benchmark}, "
          f"{len(res.monthly)} months, {res.n_stocks} stocks\n")
    fmt = res.stats.copy()
    for c in ("CAGR", "MaxDD", "HitRate"):
        fmt[c] = fmt[c].map(lambda v: f"{v:.1%}" if pd.notna(v) else "")
    fmt["Sharpe"] = fmt["Sharpe"].map(lambda v: f"{v:.2f}" if pd.notna(v) else "")
    print(fmt.to_string())
    print("\nInput diagnostics (rank IC = correlation of score with next-month return):")
    print(res.diagnostics.round(3).to_string())
    print("\n" + res.verdict)
    print("\nNot tested:")
    for k, v in UNTESTABLE.items():
        print(f"  - {k}: {v}")
    print("\nLimitations:")
    for line in LIMITATIONS:
        print(f"  - {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
