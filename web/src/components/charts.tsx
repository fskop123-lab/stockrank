/** Hand-built SVG charts: no chart library, so they share the app's type, colour and motion. */
import { motion } from "motion/react";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { money } from "../lib/format";
import { EASE_OUT } from "./fx";

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [w, setW] = useState(600);
  useLayoutEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(240, e.contentRect.width)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

function niceTicks(lo: number, hi: number, n = 4): number[] {
  const span = hi - lo || 1;
  const step0 = span / n;
  const mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= n) ?? step0;
  const out: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
  return out;
}

const fmtDate = (d: string, long = false) =>
  new Date(`${d}T00:00:00Z`).toLocaleDateString("en-US", { month: "short", year: long ? "numeric" : "2-digit", day: long ? "numeric" : undefined, timeZone: "UTC" });

export interface Line {
  name: string;
  values: (number | null)[];
  color: string;
  width?: number;
  dash?: string;
}

/** Multi-line time chart with a hover crosshair. `log` for growth-of-$1 curves. */
export function LineChart({ dates, lines, height = 300, log = false, format = (v: number) => v.toFixed(0), animateKey }: {
  dates: string[];
  lines: Line[];
  height?: number;
  log?: boolean;
  format?: (v: number) => string;
  animateKey?: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const pad = { l: 8, r: 52, t: 12, b: 26 };
  const W = width - pad.l - pad.r;
  const H = height - pad.t - pad.b;

  const { y, ticks, paths } = useMemo(() => {
    const all = lines.flatMap((l) => l.values.filter((v): v is number => v !== null && v > 0));
    let lo = Math.min(...all);
    let hi = Math.max(...all);
    if (!Number.isFinite(lo)) { lo = 0; hi = 1; }
    const tf = (v: number) => (log ? Math.log(v) : v);
    const a = tf(lo) - (tf(hi) - tf(lo)) * 0.06;
    const b = tf(hi) + (tf(hi) - tf(lo)) * 0.06;
    const y = (v: number) => pad.t + H - ((tf(v) - a) / (b - a || 1)) * H;
    const ticks = log
      ? [0.5, 1, 2, 3, 5, 10, 20, 50].filter((v) => v >= lo * 0.9 && v <= hi * 1.1)
      : niceTicks(log ? Math.exp(a) : a, log ? Math.exp(b) : b);
    const x = (i: number) => pad.l + (i / Math.max(1, dates.length - 1)) * W;
    const paths = lines.map((l) => {
      let d = "";
      l.values.forEach((v, i) => {
        if (v === null || (log && v <= 0)) return;
        d += `${d ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      });
      return d;
    });
    return { y, ticks, paths };
  }, [lines, dates.length, log, W, H, pad.t, pad.l]);

  const xAt = (i: number) => pad.l + (i / Math.max(1, dates.length - 1)) * W;
  const onMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const i = Math.round(((e.clientX - r.left - pad.l) / W) * (dates.length - 1));
    setHover(Math.min(dates.length - 1, Math.max(0, i)));
  };
  const xTicks = useMemo(() => {
    const n = Math.min(6, Math.floor(W / 110));
    return Array.from({ length: n }, (_, k) => Math.round((k / Math.max(1, n - 1)) * (dates.length - 1)));
  }, [W, dates.length]);

  return (
    <div ref={ref} className="chart">
      <svg width={width} height={height} onPointerMove={onMove} onPointerLeave={() => setHover(null)} role="img"
        aria-label={`${lines.map((l) => l.name).join(" and ")} from ${dates[0]} to ${dates[dates.length - 1]}`}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={pad.l} x2={pad.l + W} y1={y(t)} y2={y(t)} className="grid" />
            <text x={pad.l + W + 8} y={y(t) + 4} className="axis">{format(t)}</text>
          </g>
        ))}
        {xTicks.map((i) => (
          <text key={i} x={xAt(i)} y={height - 6} className="axis" textAnchor={i === 0 ? "start" : i === dates.length - 1 ? "end" : "middle"}>
            {fmtDate(dates[i])}
          </text>
        ))}
        {paths.map((d, k) => (
          <motion.path
            key={`${lines[k].name}-${animateKey ?? ""}`}
            d={d}
            fill="none"
            stroke={lines[k].color}
            strokeWidth={lines[k].width ?? 1.6}
            strokeDasharray={lines[k].dash}
            strokeLinejoin="round"
            strokeLinecap="round"
            initial={{ pathLength: 0, opacity: 0.4 }}
            animate={{ pathLength: 1, opacity: 1 }}
            transition={{ duration: 0.9, ease: EASE_OUT, delay: k * 0.06 }}
          />
        ))}
        {hover !== null && (
          <g pointerEvents="none">
            <line x1={xAt(hover)} x2={xAt(hover)} y1={pad.t} y2={pad.t + H} className="crosshair" />
            {lines.map((l) => {
              const v = l.values[hover];
              return v === null || (log && v <= 0) ? null : <circle key={l.name} cx={xAt(hover)} cy={y(v)} r={3.5} fill={l.color} stroke="var(--bg)" strokeWidth={2} />;
            })}
          </g>
        )}
      </svg>
      <div className="chart-legend">
        {hover !== null && <span className="chart-date">{fmtDate(dates[hover], true)}</span>}
        {lines.map((l) => {
          const v = hover !== null ? l.values[hover] : l.values[l.values.length - 1];
          return (
            <span key={l.name} className="legend-item">
              <i style={{ background: l.color }} />
              {l.name}
              <b>{v === null || v === undefined ? "—" : format(v)}</b>
            </span>
          );
        })}
      </div>
    </div>
  );
}

/** Analyst target range: low-high bar, median and mean ticks, current price marker. */
export function TargetRange({ low, high, mean, median, price }: { low: number; high: number; mean: number | null; median: number | null; price: number }) {
  const lo = Math.min(low, price) * 0.97;
  const hi = Math.max(high, price) * 1.03;
  const pos = (v: number) => `${((v - lo) / (hi - lo)) * 100}%`;
  const marks: { v: number | null; label: string; cls: string }[] = [
    { v: median, label: "Median", cls: "median" },
    { v: mean, label: "Mean", cls: "mean" },
  ];
  return (
    <div className="range">
      <div className="range-track">
        <motion.div
          className="range-span"
          style={{ left: pos(low), width: `calc(${pos(high)} - ${pos(low)})`, originX: 0 }}
          initial={{ scaleX: 0 }}
          animate={{ scaleX: 1 }}
          transition={{ duration: 0.7, ease: EASE_OUT }}
        />
        {marks.map((m) => m.v !== null && (
          <span key={m.label} className={`range-mark ${m.cls}`} style={{ left: pos(m.v) }}>
            <span className="range-label">{m.label} {money(m.v, 0)}</span>
          </span>
        ))}
        <motion.span className="range-price" initial={{ left: pos(lo) }} animate={{ left: pos(price) }} transition={{ type: "spring", stiffness: 120, damping: 18 }}>
          <span className="range-label">Price {money(price, 0)}</span>
        </motion.span>
      </div>
      <div className="range-ends">
        <span>Low {money(low, 0)}</span>
        <span>High {money(high, 0)}</span>
      </div>
    </div>
  );
}
