import { Download } from "lucide-react";
import { motion } from "motion/react";
import { useMemo, useState } from "react";
import type { AppCtx } from "../App";
import { Magnetic, SortIcon } from "../components/fx";
import { Empty, PageHeader, TierBadge } from "../components/ui";
import type { Scored } from "../lib/types";

interface Col {
  key: string;
  label: string;
  get: (s: Scored) => number | string | null;
  render?: (s: Scored) => React.ReactNode;
  num?: boolean;
  title?: string;
}

const pctCell = (v: number | null) =>
  v === null ? <span className="muted">—</span> : (
    <span className="pct-cell">
      <span className="pct-bar"><span style={{ transform: `scaleX(${v})` }} /></span>
      {Math.round(v * 100)}
    </span>
  );

const zCell = (v: number | null) =>
  v === null ? <span className="muted">—</span> : <span className={`zval ${v >= 0 ? "pos" : "neg"}`}>{v.toFixed(2)}</span>;

export function TableView({ ctx }: { ctx: AppCtx }) {
  const { meta, shown } = ctx;
  const [sort, setSort] = useState<{ key: string; asc: boolean }>({ key: "rank", asc: true });

  const cols: Col[] = useMemo(() => [
    { key: "rank", label: "#", get: (s) => s.rank, num: true },
    { key: "t", label: "Ticker", get: (s) => s.t, render: (s) => <strong>{s.t}</strong> },
    { key: "name", label: "Name", get: (s) => s.name },
    { key: "tier", label: "Tier", get: (s) => "SABCDFN".indexOf(s.tier[0]), render: (s) => <TierBadge tier={s.tier} size="sm" /> },
    { key: "sector", label: "Sector", get: (s) => s.sector },
    { key: "blend", label: "Blend", get: (s) => s.blend, render: (s) => pctCell(s.blend), num: true, title: "Average of the two percentiles" },
    { key: "compPct", label: "Composite", get: (s) => s.compPct, render: (s) => pctCell(s.compPct), num: true },
    { key: "potPct", label: "Potential", get: (s) => s.potPct, render: (s) => pctCell(s.potPct), num: true },
    ...[...meta.compositeFactors, ...meta.potentialFactors].map((f): Col => ({
      key: `f_${f}`, label: meta.factorLabels[f], get: (s) => s.f[f], render: (s) => zCell(s.f[f]), num: true, title: "Factor score: sector-neutral z-score average",
    })),
    { key: "cov", label: "Coverage", get: (s) => s.cov, render: (s) => `${Math.round((s.cov ?? 0) * 100)}%`, num: true },
    { key: "cap", label: "Mkt cap $B", get: (s) => s.cap, render: (s) => (s.cap === null ? "—" : (s.cap / 1e9).toFixed(1)), num: true },
  ], [meta]);

  const rows = useMemo(() => {
    const c = cols.find((x) => x.key === sort.key)!;
    return [...shown].sort((a, b) => {
      const va = c.get(a);
      const vb = c.get(b);
      if (va === null && vb === null) return 0;
      if (va === null) return 1; // missing values always last
      if (vb === null) return -1;
      const r = typeof va === "string" ? va.localeCompare(vb as string) : (va as number) - (vb as number);
      return sort.asc ? r : -r;
    });
  }, [shown, cols, sort]);

  const animate = rows.length <= 160;

  const csv = () => {
    const head = ["Rank", "Ticker", "Name", "Tier", "Sector", "Blend pct", "Composite pct", "Potential pct",
      ...[...meta.compositeFactors, ...meta.potentialFactors].map((f) => meta.factorLabels[f]), "Coverage", "Market cap", "Reason"];
    const esc = (v: unknown) => (v === null || v === undefined ? "" : /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v));
    const body = rows.map((s) => [s.rank, s.t, s.name, s.tier, s.sector, s.blend, s.compPct, s.potPct,
      ...[...meta.compositeFactors, ...meta.potentialFactors].map((f) => s.f[f]), s.cov, s.cap, `${s.tier}: ${s.reason}`].map(esc).join(","));
    const blob = new Blob([[head.join(","), ...body].join("\n")], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${ctx.data.universe}-tiers.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  return (
    <div className="table-view">
      <PageHeader title="All stocks" sub="Factor columns are sector-neutral z-scores: 0 is the sector average, +1 is one standard deviation better. Click a header to sort, a row to open.">
        <Magnetic>
          <button type="button" className="btn btn-secondary" onClick={csv}><Download size={15} /> Download CSV</button>
        </Magnetic>
      </PageHeader>
      {rows.length === 0 ? (
        <Empty title="No stocks match these filters"><button type="button" className="btn btn-secondary" onClick={ctx.clearFilters}>Clear filters</button></Empty>
      ) : (
        <div className="table-scroll">
          <table className="data">
            <thead>
              <tr>
                {cols.map((c) => {
                  const on = sort.key === c.key;
                  return (
                    <th key={c.key} className={c.num ? "num" : ""} aria-sort={on ? (sort.asc ? "ascending" : "descending") : "none"} title={c.title}>
                      <button type="button" className={`th-btn ${on ? "on" : ""}`}
                        onClick={() => setSort((s) => ({ key: c.key, asc: s.key === c.key ? !s.asc : c.key === "rank" || c.key === "t" || c.key === "name" || c.key === "sector" || c.key === "tier" }))}>
                        {c.label}
                        <SortIcon dir={on ? (sort.asc ? "asc" : "desc") : null} size={12} />
                      </button>
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {rows.map((s) => (
                <motion.tr
                  key={s.t}
                  layout={animate ? "position" : false}
                  transition={{ type: "spring", stiffness: 420, damping: 40 }}
                  tabIndex={0}
                  onClick={() => ctx.open(s.t)}
                  onKeyDown={(e) => e.key === "Enter" && ctx.open(s.t)}
                  className="row-link"
                >
                  {cols.map((c) => (
                    <td key={c.key} className={c.num ? "num" : ""}>
                      {c.render ? c.render(s) : (c.get(s) ?? "—")}
                    </td>
                  ))}
                </motion.tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
