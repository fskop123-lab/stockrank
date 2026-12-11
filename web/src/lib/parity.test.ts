/**
 * Cross-language parity: the TypeScript ranking must match the Python engine exactly.
 * Regenerate the fixture with `python -m stockrank.export --fixture web/src/lib/parity.fixture.json`.
 */
import { describe, expect, it } from "vitest";
import fixture from "./parity.fixture.json";
import { pctRank, scoreUniverse, weightedMean, type ModelConfig } from "./scoring";
import type { StockRaw, Tier } from "./types";

const cfg: ModelConfig = {
  compositeFactors: ["value", "quality", "growth", "momentum", "risk"],
  potentialFactors: ["upside", "sentiment", "revisions", "acceleration", "valuation_gap", "trend"],
  tiers: ["S", "A", "B", "C", "D", "F"],
  tierCuts: [0.05, 0.2, 0.5, 0.8, 0.95, 1.0],
  minCoverage: 0.5,
};

const stocks: StockRaw[] = fixture.stocks.map((s) => ({
  t: s.t, name: s.t, sector: "", industry: null, cap: null, price: null, cov: s.cov,
  f: s.f as Record<string, number | null>, reason: "", nAnalysts: null,
}));

describe("parity with stockrank/scoring.py", () => {
  fixture.cases.forEach((c, i) => {
    it(`weight set ${i + 1} gives the same tier, rank and blend for every stock`, () => {
      const scored = scoreUniverse(stocks, c.weights, cfg);
      const expected = c.expected as Record<string, { tier: Tier; rank: number | null; blend: number | null }>;
      expect(scored).toHaveLength(Object.keys(expected).length);
      for (const s of scored) {
        const e = expected[s.t];
        expect(s.tier, s.t).toBe(e.tier);
        expect(s.rank, s.t).toBe(e.rank);
        if (e.blend === null) expect(s.blend).toBeNull();
        else expect(s.blend!).toBeCloseTo(e.blend, 9);
      }
    });
  });
});

describe("building blocks", () => {
  it("pctRank averages ties and skips missing values like pandas", () => {
    expect(pctRank([3, 1, 3, null, 2])).toEqual([3.5 / 4, 1 / 4, 3.5 / 4, null, 2 / 4]);
  });
  it("weightedMean renormalises over available factors and ignores zero weights", () => {
    expect(weightedMean({ a: 1, b: null, c: 3 }, ["a", "b", "c"], { a: 1, b: 5, c: 3 })).toBeCloseTo(2.5);
    expect(weightedMean({ a: 1 }, ["a"], { a: 0 })).toBeNull();
  });
  it("stocks under the coverage floor are not rated", () => {
    const s = scoreUniverse([{ ...stocks[0], cov: 0.3 }, stocks[1]], {}, cfg);
    expect(s.find((x) => x.cov === 0.3)!.tier).toBe("NR");
  });
});
