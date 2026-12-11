import { useMemo, useState } from "react";
import type { AppCtx } from "../App";
import { LineChart } from "../components/charts";
import { Empty, PageHeader, Panel } from "../components/ui";
import { useJSON } from "../lib/data";
import { signedPct } from "../lib/format";
import type { Backtest } from "../lib/types";

export function BacktestView({ ctx }: { ctx: AppCtx }) {
  const { meta, data } = ctx;
  const bt = useJSON<Backtest>(`${data.universe}.backtest.json`);
  const [hidden, setHidden] = useState<string[]>([]);

  const lines = useMemo(() => {
    if (bt?.status !== "ready") return [];
    return Object.entries(bt.data.curves.series)
      .filter(([k]) => !hidden.includes(k))
      .map(([k, v]) => ({
        name: k,
        values: v,
        color: k === "Benchmark" ? "var(--text-2)" : `var(--tier-${k})`,
        width: k === "S" || k === "F" ? 2.2 : 1.4,
        dash: k === "Benchmark" ? "4 4" : undefined,
      }));
  }, [bt, hidden]);

  if (bt?.status === "error") return <Empty title="No backtest for this index yet">It's computed during the nightly export.</Empty>;
  if (bt?.status !== "ready") return <div className="sk sk-chart" />;
  const b = bt.data;

  return (
    <div className="backtest">
      <PageHeader
        title="Backtest"
        sub={`${b.months} months, ${b.start} to ${b.end}, ${b.stocks} stocks, benchmark ${b.benchmark}. Each month-end, stocks are scored on price-based factors only (momentum, risk, trend), cut into tiers, and each tier is held equal-weight for a month.`}
      />
      <div className={`callout ${b.stepsDown ? "good" : "warn"}`} role="status">
        <strong>{b.stepsDown ? "The tiers separate." : "The tiers don't separate cleanly."}</strong> {b.verdict}
      </div>
      <p className="muted small">Computed nightly with equal weights, so the sliders don't change this page.</p>

      <Panel
        title="Growth of $1 by tier"
        aside={
          <div className="toggles" role="group" aria-label="Show or hide lines">
            {Object.keys(b.curves.series).map((k) => {
              const on = !hidden.includes(k);
              return (
                <button key={k} type="button" aria-pressed={on} className={`pill pill-sm ${on ? "on" : ""}`}
                  style={{ "--c": k === "Benchmark" ? "var(--text-2)" : `var(--tier-${k})` } as React.CSSProperties}
                  onClick={() => setHidden((h) => (on ? [...h, k] : h.filter((x) => x !== k)))}>
                  <i className="dot" /> {k}
                </button>
              );
            })}
          </div>
        }
      >
        <LineChart dates={b.curves.dates} lines={lines} log height={340} format={(v) => `$${v.toFixed(v < 10 ? 2 : 1)}`} />
        <p className="muted small">Log scale: equal vertical distance means equal percentage change.</p>
      </Panel>

      <Panel title="Results by tier">
        <div className="table-scroll">
          <table className="data compact">
            <thead>
              <tr><th>Tier</th><th className="num">Annual return</th><th className="num">Sharpe</th><th className="num">Max drawdown</th><th className="num">Months beating benchmark</th><th className="num">Avg stocks</th></tr>
            </thead>
            <tbody>
              {b.stats.map((s) => (
                <tr key={s.name}>
                  <td><span className="tier-dot" style={{ background: s.name === "Benchmark" ? "var(--text-2)" : `var(--tier-${s.name})` }} />{s.name}</td>
                  <td className="num">{signedPct(s.cagr)}</td>
                  <td className="num">{s.sharpe?.toFixed(2) ?? "—"}</td>
                  <td className="num">{signedPct(s.maxDD)}</td>
                  <td className="num">{s.hitRate === null ? "—" : `${Math.round(s.hitRate * 100)}%`}</td>
                  <td className="num">{s.avgStocks?.toFixed(0) ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      <Panel title="Which inputs carry signal" aside={<span className="muted">rank IC t ≥ 2 is reliable; between −1 and 1 is noise</span>}>
        <div className="table-scroll">
          <table className="data compact">
            <thead>
              <tr><th>Input</th><th className="num">Mean IC</th><th className="num">IC t-stat</th><th className="num">Top minus bottom quintile, per year</th><th>Verdict</th></tr>
            </thead>
            <tbody>
              {b.diagnostics.map((d) => (
                <tr key={d.key}>
                  <td>{d.label}</td>
                  <td className="num">{d.ic?.toFixed(3) ?? "—"}</td>
                  <td className="num">{d.t?.toFixed(2) ?? "—"}</td>
                  <td className="num">{signedPct(d.spread)}</td>
                  <td><span className={`verdict v-${d.verdict.replace(/\s/g, "-")}`}>{d.verdict}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      <div className="grid-2">
        <Panel title="Not backtested">
          <p className="muted small">These can't be tested honestly with free data.</p>
          <dl className="deflist">
            {Object.entries(meta.untestable).map(([k, v]) => (
              <div key={k}><dt>{k}</dt><dd>{v}</dd></div>
            ))}
          </dl>
        </Panel>
        <Panel title="Limitations">
          <ul className="bullets">{meta.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
        </Panel>
      </div>
    </div>
  );
}
