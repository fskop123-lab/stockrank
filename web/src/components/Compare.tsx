import { ChevronUp, GripVertical, X } from "lucide-react";
import { AnimatePresence, motion, Reorder } from "motion/react";
import { useEffect, useRef, useState, type RefObject } from "react";
import type { AppCtx } from "../App";
import { cap, money } from "../lib/format";
import type { Scored } from "../lib/types";
import { EASE_OUT, useToast } from "./fx";
import { TierBadge } from "./ui";

type Row = { label: string; get: (s: Scored) => number | null; fmt: (v: number | null, s: Scored) => React.ReactNode; best?: "max" | "min" };

export function CompareDock({ ctx, dockRef, dragging }: {
  ctx: AppCtx;
  dockRef: RefObject<HTMLDivElement | null>;
  dragging: boolean;
}) {
  const toast = useToast();
  const [expanded, setExpanded] = useState(false);
  const items = ctx.compare.map((t) => ctx.scored.find((s) => s.t === t)).filter((s): s is Scored => !!s);
  // Open the sheet at the moment a comparison becomes possible (the second stock), close it when empty.
  const prevCount = useRef(items.length);
  useEffect(() => {
    if (prevCount.current < 2 && items.length >= 2) setExpanded(true);
    if (items.length === 0) setExpanded(false);
    prevCount.current = items.length;
  }, [items.length]);
  const factors = [...ctx.meta.compositeFactors, ...ctx.meta.potentialFactors];
  const label = (f: string) => ctx.meta.factorLabels[f];

  const remove = (t: string) => {
    const before = ctx.compare;
    ctx.setCompare(before.filter((x) => x !== t));
    toast(`Removed ${t} from compare`, () => ctx.setCompare(before));
  };

  const extreme = (s: Scored, dir: 1 | -1) => {
    let best: string | null = null;
    for (const f of factors) {
      const v = s.f[f];
      if (v === null) continue;
      if (best === null || (v - (s.f[best] as number)) * dir > 0) best = f;
    }
    return best;
  };

  const rows: Row[] = [
    { label: "Rank", get: (s) => s.rank, fmt: (v, s) => (v === null ? "NR" : `${v} of ${s.nRated}`), best: "min" },
    { label: "Blend pct", get: (s) => s.blend, fmt: (v) => (v === null ? "—" : Math.round(v * 100)), best: "max" },
    { label: "Composite pct", get: (s) => s.compPct, fmt: (v) => (v === null ? "—" : Math.round(v * 100)), best: "max" },
    { label: "Potential pct", get: (s) => s.potPct, fmt: (v) => (v === null ? "—" : Math.round(v * 100)), best: "max" },
    { label: "Strongest", get: () => null, fmt: (_, s) => label(extreme(s, 1) ?? "") ?? "—" },
    { label: "Weakest", get: () => null, fmt: (_, s) => label(extreme(s, -1) ?? "") ?? "—" },
    { label: "Price", get: (s) => s.price, fmt: (v) => money(v) },
    { label: "Market cap", get: (s) => s.cap, fmt: (v) => cap(v) },
  ];

  const bestOf = (r: Row) => {
    if (!r.best || items.length < 2) return null;
    const vals = items.map((s) => r.get(s)).filter((v): v is number => v !== null);
    if (!vals.length) return null;
    return r.best === "max" ? Math.max(...vals) : Math.min(...vals);
  };

  const visible = dragging || items.length > 0;
  return (
    <motion.div
      ref={dockRef}
      initial={false}
      animate={{ opacity: visible ? 1 : 0, y: visible ? 0 : 24 }}
      style={{ pointerEvents: visible ? "auto" : "none" }}
      layout
      className={`dock ${dragging ? "armed" : ""} ${items.length ? "has" : ""} ${visible ? "" : "gone"}`}
      transition={{ layout: { duration: 0.32, ease: EASE_OUT } }}
      aria-label="Compare"
    >
      <motion.div layout="position" className="dock-bar">
        <span className="dock-title">Compare</span>
        {items.length === 0 ? (
          <span className="dock-hint">
            Drop here to compare (up to 4)
          </span>
        ) : (
          <Reorder.Group axis="x" values={ctx.compare} onReorder={ctx.setCompare} className="dock-chips" as="ul">
            {items.map((s) => (
              <Reorder.Item key={s.t} value={s.t} className="dock-chip" as="li"
                initial={{ opacity: 0, scale: 0.6 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.6 }}
                whileDrag={{ scale: 1.06 }}>
                <GripVertical size={12} className="grip" aria-hidden />
                <TierBadge tier={s.tier} size="sm" />
                <button type="button" className="link-btn" onClick={() => ctx.open(s.t)}>{s.t}</button>
                <button type="button" className="icon-x" onClick={() => remove(s.t)} aria-label={`Remove ${s.t}`}>
                  <X size={12} />
                </button>
              </Reorder.Item>
            ))}
          </Reorder.Group>
        )}
        {items.length > 0 && (
          <button type="button" className="btn btn-ghost btn-icon dock-toggle" onClick={() => setExpanded((e) => !e)} aria-expanded={expanded} aria-label={expanded ? "Collapse comparison" : "Expand comparison"}>
            <motion.span animate={{ rotate: expanded ? 180 : 0 }} transition={{ duration: 0.25, ease: EASE_OUT }} style={{ display: "inline-flex" }}>
              <ChevronUp size={16} />
            </motion.span>
          </button>
        )}
      </motion.div>
      <AnimatePresence initial={false}>
        {expanded && items.length > 0 && (
          <motion.div
            key="table"
            className="dock-body"
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: "auto" }}
            exit={{ opacity: 0, height: 0 }}
            transition={{ duration: 0.3, ease: EASE_OUT }}
          >
            <div className="dock-scroll">
            <table className="compare-table">
              <thead>
                <tr>
                  <th />
                  {items.map((s) => (
                    <th key={s.t} scope="col">
                      <span className="cmp-head">{s.t} <TierBadge tier={s.tier} size="sm" /></span>
                      <span className="muted cmp-name">{s.name}</span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const best = bestOf(r);
                  return (
                    <tr key={r.label}>
                      <th scope="row">{r.label}</th>
                      {items.map((s) => {
                        const v = r.get(s);
                        return (
                          <td key={s.t} className={best !== null && v === best ? "best" : ""}>
                            {r.fmt(v, s)}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.div>
  );
}
