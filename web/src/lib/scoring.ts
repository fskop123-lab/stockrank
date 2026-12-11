/**
 * The weight-dependent last step of the model, ported from stockrank/scoring.py.
 *
 * Python ships each stock's factor scores (sector-neutral z-score averages, already gated and
 * clipped). This file turns them into Composite and Potential (weighted means that skip missing
 * factors and renormalise), their percentiles, the 50/50 blend, the rank and the S-F tier.
 * parity.test.ts checks it against Python's own output for three weight sets.
 */
import type { Scored, StockRaw, Tier, Weights } from "./types";

export interface ModelConfig {
  compositeFactors: string[];
  potentialFactors: string[];
  tiers: Tier[];
  tierCuts: number[];
  minCoverage: number;
}

/** scoring.weighted_mean: skip missing values, renormalise the weights per stock. */
export function weightedMean(f: Record<string, number | null>, cols: string[], w: Weights): number | null {
  let num = 0;
  let den = 0;
  for (const c of cols) {
    const wt = w[c] ?? 1;
    if (!(wt > 0)) continue;
    const v = f[c];
    if (v === null || v === undefined || Number.isNaN(v)) continue;
    num += v * wt;
    den += wt;
  }
  return den > 0 ? num / den : null;
}

/** pandas Series.rank(pct=True): average rank for ties, divided by the count of non-missing values. */
export function pctRank(values: (number | null)[]): (number | null)[] {
  const idx = values
    .map((v, i) => [v, i] as const)
    .filter((p): p is readonly [number, number] => p[0] !== null && !Number.isNaN(p[0]));
  idx.sort((a, b) => a[0] - b[0]);
  const out: (number | null)[] = values.map(() => null);
  const n = idx.length;
  let i = 0;
  while (i < n) {
    let j = i;
    while (j + 1 < n && idx[j + 1][0] === idx[i][0]) j++;
    const avg = (i + j) / 2 + 1;
    for (let k = i; k <= j; k++) out[idx[k][1]] = avg / n;
    i = j + 1;
  }
  return out;
}

/** Descending rank with ties broken by original order (pandas method="first"). */
function rankFirstDesc(values: (number | null)[]): (number | null)[] {
  const idx = values
    .map((v, i) => [v, i] as const)
    .filter((p): p is readonly [number, number] => p[0] !== null);
  idx.sort((a, b) => b[0] - a[0] || a[1] - b[1]);
  const out: (number | null)[] = values.map(() => null);
  idx.forEach(([, i], r) => (out[i] = r + 1));
  return out;
}

/** scoring.assign_tiers on an already computed descending rank. */
export function tierForRank(rank: number, n: number, cfg: ModelConfig): Tier {
  const pos = (rank - 0.5) / n;
  let k = 0;
  while (k < cfg.tierCuts.length && cfg.tierCuts[k] <= pos) k++; // searchsorted(side="right")
  return cfg.tiers[Math.min(k, cfg.tiers.length - 1)];
}

export function scoreUniverse(stocks: StockRaw[], weights: Weights, cfg: ModelConfig): Scored[] {
  const composite = stocks.map((s) => weightedMean(s.f, cfg.compositeFactors, weights));
  const potential = stocks.map((s) => weightedMean(s.f, cfg.potentialFactors, weights));
  const compPct = pctRank(composite);
  const potPct = pctRank(potential);
  const blend = stocks.map((_, i) => {
    const parts = [compPct[i], potPct[i]].filter((v): v is number => v !== null);
    return parts.length ? parts.reduce((a, b) => a + b, 0) / parts.length : null;
  });
  const rated = stocks.map((s) => (s.cov ?? 0) >= cfg.minCoverage);
  const blendRated = blend.map((b, i) => (rated[i] ? b : null));
  const rank = rankFirstDesc(blendRated);
  const nRated = blendRated.filter((b) => b !== null).length;

  const scored: Scored[] = stocks.map((s, i) => ({
    ...s,
    composite: composite[i],
    potential: potential[i],
    compPct: compPct[i],
    potPct: potPct[i],
    blend: blend[i],
    rank: rank[i],
    nRated,
    tier: rank[i] === null ? "NR" : tierForRank(rank[i] as number, nRated, cfg),
  }));
  return scored.sort((a, b) => {
    if (a.rank !== null && b.rank !== null) return a.rank - b.rank;
    if (a.rank !== null) return -1;
    if (b.rank !== null) return 1;
    return (b.blend ?? -1) - (a.blend ?? -1);
  });
}

/** Each factor's percentile among rated stocks, for the detail page's factor bars. */
export function factorPercentiles(scored: Scored[], factors: string[]): Map<string, Record<string, number | null>> {
  const rated = scored.filter((s) => s.tier !== "NR");
  const out = new Map<string, Record<string, number | null>>();
  for (const s of rated) out.set(s.t, {});
  for (const f of factors) {
    const pct = pctRank(rated.map((s) => s.f[f] ?? null));
    rated.forEach((s, i) => (out.get(s.t)![f] = pct[i]));
  }
  return out;
}
