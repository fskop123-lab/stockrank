export type Tier = "S" | "A" | "B" | "C" | "D" | "F" | "NR";
export type Weights = Record<string, number>;

export interface MetricMeta {
  key: string;
  factor: string;
  score: "composite" | "potential";
  direction: number;
  label: string;
  formula: string;
  priceBased: boolean;
}

export interface UniverseMeta {
  key: string;
  label: string;
  benchmark: string;
  available: boolean;
  updated?: string;
  count?: number;
  backtest?: boolean;
}

export interface Meta {
  schema: number;
  generated: string;
  disclaimer: string;
  minCoverage: number;
  tiers: Tier[];
  tierCuts: number[];
  tierColors: Record<string, string>;
  compositeFactors: string[];
  potentialFactors: string[];
  factorLabels: Record<string, string>;
  metrics: MetricMeta[];
  untestable: Record<string, string>;
  limitations: string[];
  universes: UniverseMeta[];
}

export interface StockRaw {
  t: string;
  name: string;
  sector: string;
  industry: string | null;
  cap: number | null;
  price: number | null;
  cov: number | null;
  f: Record<string, number | null>;
  reason: string;
  nAnalysts: number | null;
}

export interface Mover {
  t: string;
  from: Tier;
  to: Tier;
  steps: number;
}

export interface UniverseData {
  schema: number;
  universe: string;
  label: string;
  benchmark: string;
  updated: string;
  stocks: StockRaw[];
  movers: { from: string; to: string; items: Mover[] };
}

export interface Scored extends StockRaw {
  composite: number | null;
  potential: number | null;
  compPct: number | null;
  potPct: number | null;
  blend: number | null;
  tier: Tier;
  rank: number | null;
  nRated: number;
}

export interface InputRow {
  k: string;
  v: number | null;
  text: string;
  z: number | null;
  src: string | null;
  asof: string | null;
}

export interface Detail {
  why: Record<string, string>;
  inputs: InputRow[];
  targets: { low: number | null; high: number | null; mean: number | null; median: number | null; rec: number | null };
}

export interface PriceSeries {
  d: string[];
  c: number[];
}

export interface BacktestStat {
  name: string;
  cagr: number | null;
  sharpe: number | null;
  maxDD: number | null;
  hitRate: number | null;
  months: number | null;
  avgStocks: number | null;
}

export interface Backtest {
  universe: string;
  benchmark: string;
  stocks: number;
  months: number;
  start: string;
  end: string;
  stepsDown: boolean;
  tierRankCorr: number | null;
  momentumTrendCorr: number | null;
  verdict: string;
  stats: BacktestStat[];
  curves: { dates: string[]; series: Record<string, (number | null)[]> };
  diagnostics: { key: string; label: string; ic: number | null; t: number | null; spread: number | null; verdict: string }[];
}

export type View = "board" | "table" | "sectors" | "stock" | "backtest" | "method";
