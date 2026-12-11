import { ArrowLeft, ChevronLeft, ChevronRight, ChevronDown, Plus, Check } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useMemo, useRef, useState } from "react";
import type { AppCtx } from "../App";
import { LineChart, TargetRange } from "../components/charts";
import { EASE_OUT, ExpandButton, Magnetic, NumberTicker } from "../components/fx";
import { Bar, Empty, Panel, Segmented, TierBadge, TIER_VAR } from "../components/ui";
import { useJSON } from "../lib/data";
import { cap, money, ordinal, signedPct } from "../lib/format";
import { factorPercentiles } from "../lib/scoring";
import type { Detail, PriceSeries, Scored } from "../lib/types";

type Span = "1Y" | "3Y" | "5Y" | "10Y";

function explanation(s: Scored, d: Detail | null, label: string, factorLabels: Record<string, string>): string {
  if (s.tier === "NR") {
    return `${s.t} is not rated because only ${Math.round((s.cov ?? 0) * 100)}% of the 26 inputs could be collected from free sources, below the 50% needed for a fair comparison.`;
  }
  const out = [
    `${s.t} ranks ${s.rank} of ${s.nRated} in the ${label} and lands in tier ${s.tier}, with its Composite (fundamentals) score in the ${ordinal(Math.round((s.compPct ?? 0) * 100))} percentile and its Potential (6-12 month signals) score in the ${ordinal(Math.round((s.potPct ?? 0) * 100))} percentile.`,
  ];
  const scores = Object.entries(s.f).filter((e): e is [string, number] => e[1] !== null).sort((a, b) => b[1] - a[1]);
  const detail = (f: string) => (d?.why[f] ? ` (${d.why[f]})` : "");
  const top = scores.slice(0, 2).map(([f]) => f);
  if (top.length) out.push(`Its strongest factors are ${top.map((f) => `${factorLabels[f].toLowerCase()}${detail(f)}`).join(" and ")}.`);
  const low = scores[scores.length - 1];
  if (low && !top.includes(low[0]) && low[1] < 0) out.push(`The biggest drag is ${factorLabels[low[0]].toLowerCase()}${detail(low[0])}.`);
  let note = `The scores use ${Math.round((s.cov ?? 0) * 100)}% of the 26 inputs`;
  if (s.nAnalysts !== null && s.nAnalysts < 5) note += `, and the analyst signals rest on only ${s.nAnalysts} analyst${s.nAnalysts === 1 ? "" : "s"}`;
  out.push(`${note}.`);
  return out.join(" ");
}

export function StockView({ ctx, ticker }: { ctx: AppCtx; ticker: string | null }) {
  const { scored, meta, data } = ctx;
  const list = ctx.shown.length ? ctx.shown : scored;
  const s = scored.find((x) => x.t === ticker) ?? list[0];
  const idx = list.findIndex((x) => x.t === s?.t);
  const prevIdx = useRef(idx);
  const dir = idx >= prevIdx.current ? 1 : -1;
  useEffect(() => {
    prevIdx.current = idx;
  }, [idx]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest("input, select, textarea")) return;
      if (e.key === "ArrowRight" && idx < list.length - 1) ctx.open(list[idx + 1].t);
      if (e.key === "ArrowLeft" && idx > 0) ctx.open(list[idx - 1].t);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [idx, list, ctx]);

  if (!s) return <Empty title="No stock to show" />;
  const inCompare = ctx.compare.includes(s.t);

  return (
    <div className="stock">
      <div className="stock-nav">
        <ExpandButton icon={<ArrowLeft size={16} />} label="Back to board" onClick={() => ctx.go("board")} />
        <label className="select-wrap stock-pick">
          <span className="sr-only">Stock</span>
          <select value={s.t} onChange={(e) => ctx.open(e.target.value)}>
            {scored.map((x) => (
              <option key={x.t} value={x.t}>{x.t} · {x.name} ({x.tier})</option>
            ))}
          </select>
        </label>
        <div className="stepper">
          <button type="button" className="btn btn-ghost btn-icon" disabled={idx <= 0} onClick={() => ctx.open(list[idx - 1].t)} aria-label="Previous stock (left arrow)">
            <ChevronLeft size={16} />
          </button>
          <span className="muted">{idx + 1} / {list.length}</span>
          <button type="button" className="btn btn-ghost btn-icon" disabled={idx >= list.length - 1} onClick={() => ctx.open(list[idx + 1].t)} aria-label="Next stock (right arrow)">
            <ChevronRight size={16} />
          </button>
        </div>
        <Magnetic className="push-right">
          <button type="button" className={`btn ${inCompare ? "btn-secondary" : "btn-primary"}`} onClick={() => (inCompare ? ctx.go("board") : ctx.addCompare(s.t))}>
            {inCompare ? <Check size={15} /> : <Plus size={15} />}
            {inCompare ? "In compare · view board" : "Compare"}
          </button>
        </Magnetic>
      </div>

      <AnimatePresence mode="wait" initial={false} custom={dir}>
        <motion.div
          key={s.t}
          custom={dir}
          variants={{ enter: (d: number) => ({ opacity: 0, x: d * 36 }), center: { opacity: 1, x: 0 }, exit: (d: number) => ({ opacity: 0, x: d * -24, transition: { duration: 0.1 } }) }}
          initial="enter"
          animate="center"
          exit="exit"
          transition={{ duration: 0.3, ease: EASE_OUT }}
        >
          <StockBody ctx={ctx} s={s} universeLabel={data.label} benchmark={data.benchmark} universe={data.universe} factorLabels={meta.factorLabels} />
        </motion.div>
      </AnimatePresence>
    </div>
  );
}

function StockBody({ ctx, s, universeLabel, benchmark, universe, factorLabels }: {
  ctx: AppCtx; s: Scored; universeLabel: string; benchmark: string; universe: string; factorLabels: Record<string, string>;
}) {
  const detailL = useJSON<Record<string, Detail>>(`${universe}.detail.json`);
  const detail = detailL?.status === "ready" ? detailL.data[s.t] ?? null : null;
  const pct = useMemo(() => factorPercentiles(ctx.scored, [...ctx.meta.compositeFactors, ...ctx.meta.potentialFactors]), [ctx.scored, ctx.meta]);
  const fp = pct.get(s.t) ?? {};

  return (
    <>
      <header className="stock-head" style={{ "--c": TIER_VAR(s.tier) } as React.CSSProperties}>
        <div className="stock-title">
          <TierBadge tier={s.tier} size="lg" />
          <div>
            <h1>{s.t} <span className="stock-name">{s.name}</span></h1>
            <p className="page-sub">
              {s.sector}{s.industry ? ` · ${s.industry}` : ""} · market cap {cap(s.cap)} · price {money(s.price)}
            </p>
          </div>
        </div>
        <dl className="stats">
          <div><dt>Rank</dt><dd>{s.rank === null ? "NR" : <><NumberTicker value={s.rank} /><small> of {s.nRated}</small></>}</dd></div>
          <div><dt>Composite pct</dt><dd><NumberTicker value={s.compPct === null ? null : s.compPct * 100} /></dd></div>
          <div><dt>Potential pct</dt><dd><NumberTicker value={s.potPct === null ? null : s.potPct * 100} /></dd></div>
          <div><dt>Data coverage</dt><dd><NumberTicker value={(s.cov ?? 0) * 100} format={(v) => `${Math.round(v)}%`} /></dd></div>
        </dl>
      </header>

      <p className="reason"><strong>{s.tier}:</strong> {s.reason}</p>
      <p className="explain">{explanation(s, detail, universeLabel, factorLabels)}</p>

      <div className="grid-2">
        <PricePanel ticker={s.t} benchmark={benchmark} color={TIER_VAR(s.tier)} />
        <Panel title="Factor percentiles" aside={<span className="muted">within the index, 50 = middle</span>}>
          {[["Composite", ctx.meta.compositeFactors, s.compPct], ["Potential", ctx.meta.potentialFactors, s.potPct]].map(([title, fs, p]) => (
            <div key={title as string} className="fbars">
              <div className="fbars-head"><span>{title as string}</span><b>{p === null ? "—" : Math.round((p as number) * 100)}</b></div>
              {(fs as string[]).map((f, i) => (
                <div key={f} className="fbar">
                  <span>{factorLabels[f]}</span>
                  <Bar value={fp[f] ?? null} color={TIER_VAR(s.tier)} delay={i * 0.035} />
                  <b>{fp[f] === null || fp[f] === undefined ? "—" : Math.round((fp[f] as number) * 100)}</b>
                </div>
              ))}
            </div>
          ))}
        </Panel>
      </div>

      <Panel title="Analyst price targets">
        {detail && detail.targets.low !== null && detail.targets.high !== null && s.price !== null ? (
          <>
            <TargetRange low={detail.targets.low} high={detail.targets.high} mean={detail.targets.mean} median={detail.targets.median} price={s.price} />
            <p className="muted small">
              {s.nAnalysts ?? "?"} analysts · mean target {detail.targets.mean ? signedPct(detail.targets.mean / s.price - 1, 0) : "—"} vs price ·
              average rating {detail.targets.rec?.toFixed(2) ?? "—"} (1 = strong buy, 5 = sell). Targets are 12-month and historically
              optimistic; read them as sentiment, not a forecast.
            </p>
          </>
        ) : detailL?.status === "loading" ? <div className="sk sk-line" /> : <p className="muted">No analyst targets available.</p>}
      </Panel>

      <Panel title="Every input, with its source" aside={<span className="muted">open a factor to see what's inside it</span>}>
        {detail ? <Inputs s={s} detail={detail} ctx={ctx} /> : <div className="sk sk-row" />}
      </Panel>
    </>
  );
}

function PricePanel({ ticker, benchmark, color }: { ticker: string; benchmark: string; color: string }) {
  const [span, setSpan] = useState<Span>("1Y");
  const a = useJSON<PriceSeries>(`prices/${ticker.replace("/", "-")}.json`);
  const b = useJSON<PriceSeries>(`prices/${benchmark}.json`);
  const series = useMemo(() => {
    if (a?.status !== "ready" || b?.status !== "ready") return null;
    const years = Number(span.replace("Y", ""));
    const last = a.data.d[a.data.d.length - 1];
    const start = new Date(`${last}T00:00:00Z`);
    start.setUTCFullYear(start.getUTCFullYear() - years);
    const startS = start.toISOString().slice(0, 10);
    const bMap = new Map(b.data.d.map((d, i) => [d, b.data.c[i]]));
    const dates: string[] = [];
    const sa: number[] = [];
    const sb: number[] = [];
    let lastB: number | null = null;
    a.data.d.forEach((d, i) => {
      lastB = bMap.get(d) ?? lastB;
      if (d < startS || lastB === null) return;
      dates.push(d);
      sa.push(a.data.c[i]);
      sb.push(lastB);
    });
    if (dates.length < 2) return null;
    return { dates, a: sa.map((v) => (v / sa[0]) * 100), b: sb.map((v) => (v / sb[0]) * 100) };
  }, [a, b, span]);

  return (
    <Panel
      title={`${ticker} vs ${benchmark}`}
      aside={<Segmented<Span> id="span" label="Period" value={span} onChange={setSpan} options={["1Y", "3Y", "5Y", "10Y"].map((v) => ({ value: v as Span, label: v }))} />}
    >
      {a?.status === "error" ? (
        <p className="muted">No price history cached for this stock.</p>
      ) : !series ? (
        <div className="sk sk-chart" />
      ) : (
        <LineChart
          dates={series.dates}
          animateKey={`${ticker}-${span}`}
          lines={[
            { name: ticker, values: series.a, color, width: 2 },
            { name: benchmark, values: series.b, color: "var(--text-3)", width: 1.4, dash: "4 4" },
          ]}
        />
      )}
      <p className="muted small">Growth of 100 over the period, adjusted for dividends and splits.</p>
    </Panel>
  );
}

function Inputs({ s, detail, ctx }: { s: Scored; detail: Detail; ctx: AppCtx }) {
  const [open, setOpen] = useState<string | null>(null);
  const byFactor = useMemo(() => {
    const m = new Map<string, typeof detail.inputs>();
    for (const r of detail.inputs) {
      const f = ctx.meta.metrics.find((x) => x.key === r.k)!.factor;
      if (!m.has(f)) m.set(f, []);
      m.get(f)!.push(r);
    }
    return m;
  }, [detail, ctx.meta.metrics]);
  const metric = (k: string) => ctx.meta.metrics.find((m) => m.key === k)!;

  return (
    <div className="acc">
      {[...byFactor].map(([f, rows]) => {
        const on = open === f;
        const z = s.f[f];
        const have = rows.filter((r) => r.v !== null).length;
        return (
          <motion.div key={f} layout className={`acc-item ${on ? "open" : ""}`} transition={{ layout: { duration: 0.28, ease: EASE_OUT } }}>
            <motion.button layout="position" type="button" className="acc-head" aria-expanded={on} onClick={() => setOpen(on ? null : f)}>
              <span className="acc-title">{ctx.meta.factorLabels[f]}</span>
              <span className="muted">{have}/{rows.length} inputs</span>
              <span className={`zval ${z === null ? "" : z >= 0 ? "pos" : "neg"}`}>{z === null ? "—" : `${z >= 0 ? "+" : "−"}${Math.abs(z).toFixed(2)}`}</span>
              <motion.span animate={{ rotate: on ? 180 : 0 }} transition={{ duration: 0.22 }} className="acc-chev"><ChevronDown size={16} /></motion.span>
            </motion.button>
            <AnimatePresence initial={false}>
              {on && (
                <motion.div
                  key="body"
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: "auto" }}
                  exit={{ opacity: 0, height: 0 }}
                  transition={{ duration: 0.26, ease: EASE_OUT }}
                  className="acc-body"
                >
                  <table className="inputs">
                    <thead>
                      <tr><th>Input</th><th>Value</th><th>Score (z)</th><th>Source</th><th>As of (UTC)</th></tr>
                    </thead>
                    <tbody>
                      {rows.map((r) => (
                        <tr key={r.k}>
                          <td>
                            {metric(r.k).label}
                            <span className="formula">{metric(r.k).formula}</span>
                          </td>
                          <td className="num">{r.text}</td>
                          <td className="num"><span className={`zval ${r.z === null ? "" : r.z >= 0 ? "pos" : "neg"}`}>{r.z === null ? "—" : r.z.toFixed(2)}</span></td>
                          <td>{r.src ?? <span className="muted">missing</span>}</td>
                          <td className="muted">{r.asof ? r.asof.replace("T", " ").replace("Z", "") : ""}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </motion.div>
              )}
            </AnimatePresence>
          </motion.div>
        );
      })}
    </div>
  );
}
