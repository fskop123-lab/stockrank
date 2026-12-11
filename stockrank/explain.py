"""Plain-English reasons built from each stock's strongest and weakest inputs."""
from __future__ import annotations

import math

import pandas as pd

from .factors import FACTOR_LABELS, METRIC_BY_KEY, METRICS

STRONG = 0.5   # z-score needed to call something a strength
WEAK = -0.5


def _f(v) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return math.nan
    return v


def _updown(v: float, noun: str, window: str) -> str:
    return f"{noun} {'up' if v >= 0 else 'down'} {abs(v):.0%} {window}"


def phrase(key: str, row: pd.Series) -> str | None:
    """Short description of one input, e.g. 'EPS estimates up 12% in 90 days'."""
    v = _f(row.get(key))
    if key == "analyst_upside_adj":
        up, n = _f(row.get("analyst_upside")), _f(row.get("n_analysts"))
        if math.isnan(up):
            return None
        who = f"{int(n)} analyst{'s' if n != 1 else ''}" if not math.isnan(n) else "analysts"
        return f"{up:+.0%} to the mean analyst target ({who})"
    if key == "value_gap":
        pe, med = _f(row.get("fpe")), _f(row.get("sector_fpe_median"))
        if math.isnan(pe) or math.isnan(med) or med <= 0:
            return None
        d = 1 - pe / med
        return f"{abs(d):.0%} {'below' if d >= 0 else 'above'} sector P/E"
    if math.isnan(v):
        return None
    z = _f(row.get(f"z_{key}"))
    good = not math.isnan(z) and z > 0
    match key:
        case "earnings_yield":
            return f"forward P/E {1 / v:.1f}" if v > 0 else "negative forward earnings"
        case "ebitda_ev":
            return f"EV/EBITDA {1 / v:.1f}" if v > 0 else "negative EBITDA"
        case "fcf_yield":
            return f"free-cash-flow yield {v:.1%}"
        case "roe":
            return f"ROE {v:.0%}"
        case "gross_margin":
            return f"gross margin {v:.0%}"
        case "debt_to_equity":
            return f"{'low' if good else 'high'} debt (D/E {v:.2f})"
        case "eps_variability":
            return "steady earnings" if good else "volatile earnings"
        case "rev_growth_yoy":
            return _updown(v, "revenue", "year over year")
        case "eps_growth_yoy":
            return _updown(v, "earnings", "year over year")
        case "rev_cagr_3y":
            return f"revenue {v:+.0%}/yr over 3 years"
        case "eps_cagr_3y":
            return f"EPS {v:+.0%}/yr over 3 years"
        case "mom_12_1":
            return f"{'strong' if good else 'weak'} momentum ({v:+.0%} over 12-1 months)"
        case "ma200_gap":
            return f"{abs(v):.0%} {'above' if v >= 0 else 'below'} its 200-day average"
        case "vol_1y":
            return f"{'low' if good else 'high'} volatility ({v:.0%} a year)"
        case "beta_1y":
            return f"beta {v:.2f}"
        case "rel_mdd_1y":
            return ("shallower drawdown than the benchmark" if v >= 0
                    else f"drawdown {abs(v):.0%} deeper than the benchmark")
        case "rec_mean":
            return f"average analyst rating {v:.1f} (1 = strong buy)"
        case "reco_trend_3m":
            return "analysts turning more bullish" if v > 0 else (
                "analysts turning more bearish" if v < 0 else "analyst mix unchanged")
        case "eps_rev_30d":
            return _updown(v, "EPS estimates", "in 30 days")
        case "eps_rev_90d":
            return _updown(v, "EPS estimates", "in 90 days")
        case "eps_surprise_4q":
            return f"{'beat' if v >= 0 else 'missed'} EPS estimates by {abs(v):.0%} on average"
        case "rev_accel":
            return f"revenue growth {'accelerating' if v >= 0 else 'slowing'} ({v * 100:+.0f} pts)"
        case "trend_strength":
            return "above its 50- and 200-day averages" if v > 0 else "below its 50/200-day averages"
        case "rs_6m":
            return f"{'beating' if v >= 0 else 'lagging'} the benchmark by {abs(v):.0%} over 6 months"
    return None


def ranked_inputs(row: pd.Series) -> list[tuple[str, float]]:
    """(metric, z) pairs, best first, one per factor (the factor's most extreme metric)."""
    best: dict[str, tuple[str, float]] = {}
    for m in METRICS:
        z = _f(row.get(f"z_{m.key}"))
        if math.isnan(z):
            continue
        cur = best.get(m.factor)
        if cur is None or abs(z) > abs(cur[1]):
            best[m.factor] = (m.key, z)
    return sorted(best.values(), key=lambda kz: kz[1], reverse=True)


def reason_line(row: pd.Series) -> str:
    tier = row.get("tier", "NR")
    if tier == "NR":
        return f"NR: not rated, only {row.get('coverage', 0):.0%} of inputs available."
    items = ranked_inputs(row)
    pros = [p for k, z in items if z >= STRONG and (p := phrase(k, row))][:3]
    cons = [p for k, z in reversed(items) if z <= WEAK and (p := phrase(k, row))][:1]
    text = ", ".join(pros) if pros else "no standout strengths"
    if cons:
        text += f"; weak spot: {cons[0]}"
    return f"{tier}: {text[0].upper() + text[1:]}."


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def explanation(ticker: str, row: pd.Series, universe_label: str) -> str:
    """3-4 sentences for the detail page."""
    if row.get("tier") == "NR":
        return (f"{ticker} is not rated because only {row.get('coverage', 0):.0%} of the 26 inputs could "
                f"be collected from free sources, below the 50% needed for a fair comparison.")
    rank, n = int(row["rank"]), int(row["n_rated"])
    cp, pp = _f(row.get("composite_pct")), _f(row.get("potential_pct"))
    s1 = (f"{ticker} ranks {rank} of {n} in the {universe_label} and lands in tier {row['tier']}, with "
          f"its Composite (fundamentals) score in the {_ordinal(round(cp * 100))} percentile and its "
          f"Potential (6-12 month signals) score in the {_ordinal(round(pp * 100))} percentile.")
    factor_scores = {f: _f(row.get(f)) for f in FACTOR_LABELS}
    factor_scores = {f: v for f, v in factor_scores.items() if not math.isnan(v)}
    top = sorted(factor_scores, key=factor_scores.get, reverse=True)[:2]
    low = min(factor_scores, key=factor_scores.get) if factor_scores else None

    def factor_detail(f):
        keys = [m.key for m in METRICS if m.factor == f]
        zs = [(k, _f(row.get(f"z_{k}"))) for k in keys]
        zs = [(k, z) for k, z in zs if not math.isnan(z)]
        if not zs:
            return ""
        k = max(zs, key=lambda kz: kz[1])[0] if factor_scores[f] >= 0 else min(zs, key=lambda kz: kz[1])[0]
        p = phrase(k, row)
        return f" ({p})" if p else ""

    sentences = [s1]
    if top:
        parts = [f"{FACTOR_LABELS[f].lower()}{factor_detail(f)}" for f in top]
        sentences.append(f"Its strongest factors are {' and '.join(parts)}.")
    if low and low not in top and factor_scores[low] < 0:
        sentences.append(f"The biggest drag is {FACTOR_LABELS[low].lower()}{factor_detail(low)}.")
    cov = _f(row.get("coverage"))
    n_an = _f(row.get("n_analysts"))
    note = f"The scores use {cov:.0%} of the 26 inputs"
    if not math.isnan(n_an) and n_an < 5:
        note += f", and the analyst signals rest on only {int(n_an)} analyst{'s' if n_an != 1 else ''}"
    sentences.append(note + ".")
    return " ".join(sentences)


def describe_metric(key: str) -> str:
    m = METRIC_BY_KEY[key]
    return f"{m.label}: {m.formula}"
