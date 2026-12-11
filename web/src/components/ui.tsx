import { motion } from "motion/react";
import type { ReactNode } from "react";
import type { Tier } from "../lib/types";
import { Button, EASE_OUT } from "./fx";

export const TIER_VAR = (t: Tier | string) => `var(--tier-${t})`;

export function TierBadge({ tier, size = "md" }: { tier: Tier; size?: "sm" | "md" | "lg" }) {
  return (
    <span className={`tier-badge tier-badge-${size}`} style={{ "--c": TIER_VAR(tier) } as React.CSSProperties}>
      {tier}
    </span>
  );
}

/** A segmented control whose active pill slides between options (shared layoutId). */
export function Segmented<T extends string>({ id, value, options, onChange, label }: {
  id: string;
  value: T;
  options: { value: T; label: ReactNode; title?: string }[];
  onChange: (v: T) => void;
  label: string;
}) {
  return (
    <div className="segmented" role="radiogroup" aria-label={label}>
      {options.map((o) => {
        const on = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={on}
            title={o.title}
            className={`segmented-opt ${on ? "on" : ""}`}
            onClick={() => onChange(o.value)}
          >
            {on && <motion.span layoutId={`seg-${id}`} className="segmented-pill" transition={{ type: "spring", stiffness: 500, damping: 38 }} />}
            <span className="segmented-text">{o.label}</span>
          </button>
        );
      })}
    </div>
  );
}

export function PageHeader({ title, sub, children }: { title: ReactNode; sub?: ReactNode; children?: ReactNode }) {
  return (
    <header className="page-header">
      <div>
        <h1>{title}</h1>
        {sub && <p className="page-sub">{sub}</p>}
      </div>
      {children && <div className="page-tools">{children}</div>}
    </header>
  );
}

export function Panel({ title, aside, children, className }: { title?: ReactNode; aside?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`panel ${className ?? ""}`}>
      {(title || aside) && (
        <div className="panel-head">
          {title && <h2>{title}</h2>}
          {aside}
        </div>
      )}
      {children}
    </section>
  );
}

export function Bar({ value, color = "var(--text-2)", delay = 0 }: { value: number | null; color?: string; delay?: number }) {
  return (
    <span className="bar">
      <motion.span
        className="bar-fill"
        style={{ background: color, originX: 0 }}
        initial={{ scaleX: 0 }}
        animate={{ scaleX: value ?? 0 }}
        transition={{ duration: 0.6, ease: EASE_OUT, delay }}
      />
    </span>
  );
}

export function Skeleton() {
  return (
    <div className="skeleton" aria-busy="true" aria-label="Loading">
      <div className="sk sk-title" />
      <div className="sk sk-line" />
      {Array.from({ length: 6 }, (_, i) => (
        <div key={i} className="sk sk-row" style={{ animationDelay: `${i * 80}ms` }} />
      ))}
    </div>
  );
}

export function ErrorState({ message, retry }: { message: string; retry?: () => void }) {
  return (
    <div className="empty">
      <p className="empty-title">Something didn't load</p>
      <p>{message}</p>
      {retry && <Button onClick={retry}>Try again</Button>}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <p className="empty-title">{title}</p>
      {children}
    </div>
  );
}
