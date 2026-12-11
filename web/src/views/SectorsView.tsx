import { motion } from "motion/react";
import { useMemo, useState } from "react";
import type { AppCtx } from "../App";
import { EASE_OUT } from "../components/fx";
import { PageHeader, Panel, TIER_VAR } from "../components/ui";

/** Diverging fill: red below 0, green above, neutral surface at 0. */
function heat(v: number | null): string {
  if (v === null) return "transparent";
  const k = Math.min(1, Math.abs(v) / 0.6);
  const hue = v >= 0 ? "var(--up)" : "var(--down)";
  return `color-mix(in oklab, ${hue} ${Math.round(k * 62)}%, var(--surface-2))`;
}

export function SectorsView({ ctx }: { ctx: AppCtx }) {
  const { meta, scored } = ctx;
  const [hot, setHot] = useState<{ r: number; c: number } | null>(null);
  const factors = [...meta.compositeFactors, ...meta.potentialFactors];
  const cols = ["composite", "potential", ...factors];
  const labels = ["Composite", "Potential", ...factors.map((f) => meta.factorLabels[f])];

  const rows = useMemo(() => {
    const rated = scored.filter((s) => s.tier !== "NR");
    const by = new Map<string, typeof rated>();
    for (const s of rated) {
      if (!by.has(s.sector)) by.set(s.sector, []);
      by.get(s.sector)!.push(s);
    }
    const mean = (xs: (number | null)[]) => {
      const v = xs.filter((x): x is number => x !== null);
      return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
    };
    return [...by].map(([sector, list]) => ({
      sector,
      n: list.length,
      vals: cols.map((c) => mean(list.map((s) => (c === "composite" ? s.composite : c === "potential" ? s.potential : s.f[c])))),
      mix: meta.tiers.map((t) => list.filter((s) => s.tier === t).length / list.length),
    })).sort((a, b) => (b.vals[0] ?? -9) - (a.vals[0] ?? -9));
  }, [scored, meta.tiers, cols]);

  return (
    <div className="sectors">
      <PageHeader
        title="Sectors"
        sub="Average score by sector. Factor scores are sector-neutral, so this mostly shows the cross-sector parts: Composite, Potential, and sectors too small to be scored on their own."
      />
      <Panel title="Average score" aside={<span className="legend-scale"><i className="neg" />below average<i className="pos" />above</span>}>
        <div className="heat-scroll">
          <div className="heat" style={{ gridTemplateColumns: `minmax(170px, 1.4fr) repeat(${cols.length}, minmax(62px, 1fr))` }} onPointerLeave={() => setHot(null)}>
            <span />
            {labels.map((l, c) => (
              <span key={l} className={`heat-col ${hot?.c === c ? "hot" : ""}`}>{l}</span>
            ))}
            {rows.map((r, ri) => (
              <div key={r.sector} className="heat-row" style={{ display: "contents" }}>
                <span className={`heat-label ${hot?.r === ri ? "hot" : ""}`}>{r.sector} <span className="muted">{r.n}</span></span>
                {r.vals.map((v, c) => (
                  <motion.span
                    key={c}
                    className={`heat-cell ${hot && (hot.r === ri || hot.c === c) ? "lit" : ""} ${hot?.r === ri && hot.c === c ? "focus" : ""}`}
                    style={{ background: heat(v) }}
                    onPointerEnter={() => setHot({ r: ri, c })}
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    transition={{ duration: 0.4, delay: Math.min(0.5, (ri + c) * 0.012), ease: EASE_OUT }}
                  >
                    {v === null ? "—" : v.toFixed(2)}
                  </motion.span>
                ))}
              </div>
            ))}
          </div>
        </div>
      </Panel>
      <Panel title="Tier mix by sector">
        <div className="mix">
          {rows.map((r) => (
            <div key={r.sector} className="mix-row">
              <span className="mix-label">{r.sector}</span>
              <div className="mix-bar" role="img" aria-label={meta.tiers.map((t, i) => `${t} ${Math.round(r.mix[i] * 100)}%`).join(", ")}>
                {meta.tiers.map((t, i) => r.mix[i] > 0 && (
                  <motion.span
                    key={t}
                    layout
                    style={{ background: TIER_VAR(t), flexGrow: r.mix[i] }}
                    title={`${t}: ${Math.round(r.mix[i] * 100)}%`}
                    transition={{ layout: { duration: 0.4, ease: EASE_OUT } }}
                  >
                    {r.mix[i] >= 0.12 ? t : ""}
                  </motion.span>
                ))}
              </div>
            </div>
          ))}
        </div>
      </Panel>
    </div>
  );
}
