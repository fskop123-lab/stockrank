import { ChevronDown, RotateCcw, Undo2, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useMemo, useState, type ReactNode } from "react";
import { ageText, CAP_BUCKETS } from "../lib/format";
import type { Meta, UniverseData, Weights } from "../lib/types";
import { EASE_OUT, Magnetic, useToast } from "./fx";

function Fold({ title, hint, children, defaultOpen = false }: { title: string; hint?: string; children: ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className={`fold ${open ? "open" : ""}`}>
      <button type="button" className="fold-head" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span>{title}</span>
        {hint && <span className="fold-hint">{hint}</span>}
        <motion.span className="fold-chev" animate={{ rotate: open ? 180 : 0 }} transition={{ duration: 0.22, ease: EASE_OUT }}>
          <ChevronDown size={15} />
        </motion.span>
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div key="b" className="fold-body" initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.26, ease: EASE_OUT }}>
            <div className="fold-inner">{children}</div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function Pills({ options, value, onChange, label }: { options: string[]; value: string[]; onChange: (v: string[]) => void; label: string }) {
  return (
    <div className="pills" role="group" aria-label={label}>
      {options.map((o) => {
        const on = value.includes(o);
        return (
          <button
            key={o}
            type="button"
            className={`pill ${on ? "on" : ""}`}
            aria-pressed={on}
            onClick={() => onChange(on ? value.filter((x) => x !== o) : [...value, o])}
          >
            {o}
          </button>
        );
      })}
    </div>
  );
}

function WeightSlider({ f, label, value, onStart, onChange }: {
  f: string;
  label: string;
  value: number;
  onStart: () => void;
  onChange: (v: number) => void;
}) {
  const id = `w-${f}`;
  return (
    <div className={`weight ${value === 0 ? "off" : ""}`}>
      <label htmlFor={id}>{label}</label>
      <output htmlFor={id}>{value === 0 ? "Off" : `${value}×`}</output>
      <input
        id={id}
        type="range"
        min={0}
        max={3}
        step={0.25}
        value={value}
        style={{ "--p": `${(value / 3) * 100}%` } as React.CSSProperties}
        onPointerDown={onStart}
        onKeyDown={(e) => e.key.startsWith("Arrow") && onStart()}
        onChange={(e) => onChange(Number(e.target.value))}
      />
    </div>
  );
}

export function ControlPanel(props: {
  meta: Meta | null;
  data: UniverseData | null;
  weights: Weights;
  setWeights: (w: Weights, opts?: { snapshot?: boolean }) => void;
  canUndo: boolean;
  undo: () => void;
  sectors: string[];
  setSectors: (s: string[]) => void;
  caps: string[];
  setCaps: (c: string[]) => void;
  shownCount: number;
  totalCount: number;
  open: boolean;
  onClose: () => void;
}) {
  const { meta, data, weights, setWeights, canUndo, undo } = props;
  const toast = useToast();
  const sectorOptions = useMemo(() => [...new Set(data?.stocks.map((s) => s.sector) ?? [])].sort(), [data]);
  const allEqual = Object.values(weights).every((v) => v === 1);
  const filtered = props.sectors.length + props.caps.length > 0;

  const reset = () => {
    const before = weights;
    setWeights(Object.fromEntries(Object.keys(weights).map((k) => [k, 1])), { snapshot: true });
    toast("Weights reset to equal", () => setWeights(before));
  };

  const group = (title: string, hint: string, factors: string[]) => (
    <Fold title={title} hint={hint}>
      {factors.map((f) => (
        <WeightSlider
          key={f}
          f={f}
          label={meta!.factorLabels[f]}
          value={weights[f] ?? 1}
          onStart={() => setWeights(weights, { snapshot: true })}
          onChange={(v) => setWeights({ ...weights, [f]: v })}
        />
      ))}
    </Fold>
  );

  return (
    <>
      <AnimatePresence>
        {props.open && (
          <motion.div className="scrim" onClick={props.onClose} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} />
        )}
      </AnimatePresence>
      <aside id="controls" className={`controls ${props.open ? "open" : ""}`} aria-label="Filters and weights">
        <div className="drawer-head">
          <span>Filters and weights</span>
          <button type="button" className="btn btn-ghost btn-icon" onClick={props.onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>
        <section className="ctl-section">
          <div className="ctl-head">
            <h2>Filters</h2>
            {filtered && (
              <button type="button" className="link-btn" onClick={() => { props.setSectors([]); props.setCaps([]); }}>
                Clear
              </button>
            )}
          </div>
          <Fold title="Sector" hint={props.sectors.length ? `${props.sectors.length} picked` : "All"}>
            <Pills label="Sector" options={sectorOptions} value={props.sectors} onChange={props.setSectors} />
          </Fold>
          <Fold title="Size" hint={props.caps.length ? props.caps.join(", ") : "All"}>
            <Pills label="Market cap" options={CAP_BUCKETS.map(([l]) => l)} value={props.caps} onChange={props.setCaps} />
          </Fold>
          {filtered && <p className="ctl-note">Showing {props.shownCount} of {props.totalCount}. Filters hide stocks; tiers stay the same.</p>}
        </section>

        <section className="ctl-section">
          <div className="ctl-head">
            <h2>Weights</h2>
            <div className="ctl-actions">
              <AnimatePresence initial={false}>
                {canUndo && (
                  <motion.button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={undo}
                    initial={{ opacity: 0, scale: 0.8, x: 8 }}
                    animate={{ opacity: 1, scale: 1, x: 0 }}
                    exit={{ opacity: 0, scale: 0.8, x: 8 }}
                    transition={{ duration: 0.2, ease: EASE_OUT }}
                    title="Undo the last weight change"
                  >
                    <Undo2 size={14} /> Undo
                  </motion.button>
                )}
              </AnimatePresence>
              <Magnetic strength={0.2}>
                <button type="button" className="btn btn-ghost btn-sm" onClick={reset} disabled={allEqual} title="Set every factor back to 1×">
                  <RotateCcw size={14} /> Reset
                </button>
              </Magnetic>
            </div>
          </div>
          <p className="ctl-note">Change what matters to you and watch the tiers re-sort.</p>
          {meta && group("Composite", "fundamentals", meta.compositeFactors)}
          {meta && group("Potential", "6-12 months", meta.potentialFactors)}
        </section>

        <section className="ctl-section ctl-data">
          <h2>Data</h2>
          <dl>
            <dt>Updated</dt>
            <dd>{ageText(data?.updated)}</dd>
            <dt>Refresh</dt>
            <dd>Every weekday after the US close, by a free GitHub Actions job</dd>
          </dl>
        </section>
      </aside>
    </>
  );
}
