"""Scoring engine: winsorize → sector-neutral z → factors → Composite & Potential → tiers.

Pure pandas. No I/O, so it is fast enough to rerun on every slider move and easy to test.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config
from .factors import (COMPOSITE_FACTORS, METRICS, POTENTIAL_FACTORS, TIER_CUTS, TIERS,
                      default_weights, metrics_for)
from .metrics import analyst_upside_adjusted


def winsorize(s: pd.Series, lower: float = 0.01, upper: float = 0.99) -> pd.Series:
    """Clip to the 1st/99th percentile of the non-missing values."""
    s = pd.to_numeric(s, errors="coerce").astype(float)
    a = s.to_numpy(copy=True)
    valid = a[~np.isnan(a)]
    if len(valid) < 3:
        return s
    lo, hi = np.quantile(valid, [lower, upper])
    return pd.Series(np.clip(a, lo, hi), index=s.index)  # NaN stays NaN


def sector_neutral_z(values: pd.Series, sectors: pd.Series, min_sector: int = config.MIN_SECTOR_SIZE,
                     clip: float = 3.0) -> pd.Series:
    """z = (x - sector mean) / sector std after winsorizing.

    Sectors with fewer than `min_sector` stocks that have this metric are compared with the whole
    index instead, because a mean and std of 2-3 numbers are noise. Plain NumPy: this runs
    hundreds of times per backtest.
    """
    a = winsorize(values).to_numpy()
    index = values.index
    have = ~np.isnan(a)
    if have.sum() < 2:
        return pd.Series(np.nan, index=index, dtype=float)
    groups = sectors.reindex(index).astype(object).fillna("Unknown").to_numpy()
    codes, _ = pd.factorize(groups)
    k = codes.max() + 1
    x = np.where(have, a, 0.0)
    n = np.bincount(codes, weights=have.astype(float), minlength=k)
    with np.errstate(invalid="ignore", divide="ignore"):
        g_mean = np.bincount(codes, weights=x, minlength=k) / n
        dev = np.where(have, a - g_mean[codes], 0.0)
        g_std = np.sqrt(np.bincount(codes, weights=dev ** 2, minlength=k) / n)   # population std
    u_mean, u_std = a[have].mean(), a[have].std()
    small = n[codes] < min_sector
    mean = np.where(small, u_mean, g_mean[codes])
    std = np.where(small, u_std, g_std[codes])
    with np.errstate(invalid="ignore", divide="ignore"):
        z = np.where(np.isfinite(std) & (std > 0), (a - mean) / std, a * 0.0)  # all equal: neutral
    return pd.Series(np.clip(z, -clip, clip), index=index)


def group_median(values: pd.Series, sectors: pd.Series, min_sector: int = config.MIN_SECTOR_SIZE) -> pd.Series:
    """Each stock's sector median, or the index median when its sector is small."""
    v = pd.to_numeric(values, errors="coerce")
    groups = sectors.reindex(v.index).fillna("Unknown")
    counts = v.groupby(groups).transform("count")
    sector_med = v.groupby(groups).transform("median")
    return sector_med.where(counts >= min_sector, v.median())


def weighted_mean(frame: pd.DataFrame, weights: dict[str, float]) -> pd.Series:
    """Weighted mean across columns, skipping missing values and renormalising weights per row."""
    cols = [c for c in frame.columns if weights.get(c, 0) > 0]
    if not cols:
        return pd.Series(np.nan, index=frame.index)
    w = pd.Series({c: float(weights[c]) for c in cols})
    data = frame[cols]
    num = (data.fillna(0.0) * w).sum(axis=1)
    den = (data.notna() * w).sum(axis=1)
    return (num / den).where(den > 0)


def assign_tiers(blend: pd.Series) -> pd.Series:
    """S top 5%, A next 15%, B 30%, C 30%, D 15%, F bottom 5% of the non-missing values."""
    tiers = pd.Series("NR", index=blend.index, dtype=object)
    valid = blend.dropna()
    n = len(valid)
    if n == 0:
        return tiers
    order = valid.rank(ascending=False, method="first")
    pos = (order - 0.5) / n
    idx = np.searchsorted(TIER_CUTS, pos.to_numpy(), side="right")
    tiers.loc[valid.index] = [TIERS[min(i, len(TIERS) - 1)] for i in idx]
    return tiers


def score_universe(raw: pd.DataFrame, weights: dict[str, float] | None = None,
                   metric_keys: list[str] | None = None,
                   min_coverage: float = config.MIN_COVERAGE,
                   min_sector: int = config.MIN_SECTOR_SIZE) -> pd.DataFrame:
    """Score one index.

    raw: index = ticker; a 'sector' column plus raw metric columns (any may be missing).
    weights: factor -> weight (default equal). metric_keys: restrict to these metrics (backtest).
    Returns one row per ticker with z-scores (z_<metric>), factor scores, Composite, Potential,
    their percentiles, blend, rank, tier, coverage and helper columns.
    """
    weights = {**default_weights(), **(weights or {})}
    keys = metric_keys or [m.key for m in METRICS]
    used = [m for m in METRICS if m.key in keys]
    df = raw.copy()
    sectors = df["sector"] if "sector" in df else pd.Series("Unknown", index=df.index)

    def col(name):
        return pd.to_numeric(df[name], errors="coerce") if name in df else pd.Series(np.nan, index=df.index)

    # Derived inputs.
    if "analyst_upside_adj" in keys:
        df["analyst_upside"] = col("target_mean") / col("price") - 1.0
        df["analyst_upside_adj"] = [
            analyst_upside_adjusted(p, t, n, config.FULL_COVERAGE_ANALYSTS)
            for p, t, n in zip(col("price"), col("target_mean"), col("n_analysts"))]
    if "value_gap" in keys:
        ey = col("earnings_yield")
        df["fpe"] = (1.0 / ey).where(ey > 0)
        df["sector_fpe_median"] = group_median(df["fpe"], sectors, min_sector)
        df["value_gap"] = df["sector_fpe_median"] / df["fpe"] - 1.0

    out = pd.DataFrame(index=df.index)
    out["sector"] = sectors
    z = pd.DataFrame(index=df.index)
    for m in used:
        z[m.key] = sector_neutral_z(col(m.key) if m.key not in ("analyst_upside_adj", "value_gap")
                                    else pd.to_numeric(df[m.key], errors="coerce"),
                                    sectors, min_sector) * m.direction

    factors = pd.DataFrame(index=df.index)
    for f in COMPOSITE_FACTORS + POTENTIAL_FACTORS:
        cols = [m.key for m in metrics_for(f) if m.key in z.columns]
        if cols:
            factors[f] = z[cols].mean(axis=1, skipna=True)

    # Value-trap filter: a discount only counts for above-median quality.
    if "value_gap" in z.columns:
        q = factors["quality"] if "quality" in factors else pd.Series(np.nan, index=df.index)
        good_quality = q > q.median()
        z.loc[~good_quality, "value_gap"] = z.loc[~good_quality, "value_gap"].clip(upper=0.0)
        factors["valuation_gap"] = z["value_gap"]

    comp_cols = [f for f in COMPOSITE_FACTORS if f in factors]
    pot_cols = [f for f in POTENTIAL_FACTORS if f in factors]
    out["composite"] = weighted_mean(factors[comp_cols], weights) if comp_cols else np.nan
    out["potential"] = weighted_mean(factors[pot_cols], weights) if pot_cols else np.nan
    out["composite_pct"] = out["composite"].rank(pct=True)
    out["potential_pct"] = out["potential"].rank(pct=True)
    out["blend_pct"] = out[["composite_pct", "potential_pct"]].mean(axis=1, skipna=True)

    present = pd.DataFrame({m.key: (df[m.key] if m.key in df else pd.Series(np.nan, index=df.index))
                            for m in used})
    out["coverage"] = present.apply(pd.to_numeric, errors="coerce").notna().sum(axis=1) / len(used)
    rated = out["coverage"] >= min_coverage
    blend_rated = out["blend_pct"].where(rated)
    out["tier"] = assign_tiers(blend_rated)
    out["rank"] = blend_rated.rank(ascending=False, method="first")
    out["n_rated"] = int(blend_rated.notna().sum())

    for f in factors.columns:
        out[f] = factors[f]
    for k in z.columns:
        out[f"z_{k}"] = z[k]
    for extra in ("fpe", "sector_fpe_median", "analyst_upside", "analyst_upside_adj", "value_gap"):
        if extra in df:
            out[extra] = pd.to_numeric(df[extra], errors="coerce")
    return out.sort_values(["rank", "blend_pct"], ascending=[True, False], na_position="last")


def tier_movers(previous: pd.DataFrame, current: pd.DataFrame) -> pd.DataFrame:
    """Stocks whose tier changed between two tier snapshots (index = ticker, column 'tier')."""
    order = {t: i for i, t in enumerate(TIERS)}
    both = previous[["tier"]].rename(columns={"tier": "tier_from"}).join(
        current[["tier"]].rename(columns={"tier": "tier_to"}), how="inner")
    both = both[(both["tier_from"] != both["tier_to"])
                & both["tier_from"].isin(TIERS) & both["tier_to"].isin(TIERS)]
    both["steps"] = both["tier_from"].map(order) - both["tier_to"].map(order)  # + = moved up
    return both.reindex(both["steps"].abs().sort_values(ascending=False).index)
