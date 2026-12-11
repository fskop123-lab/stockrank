import { Check, Link2 } from "lucide-react";
import { motion } from "motion/react";
import { useState } from "react";
import { ageText } from "../lib/format";
import { VIEWS } from "../lib/route";
import type { Meta, View } from "../lib/types";
import { ExpandButton, Magnetic, SlidersCloseIcon } from "./fx";

export function Logo() {
  return (
    <svg width="22" height="22" viewBox="0 0 32 32" aria-hidden>
      <rect x="4" y="5" width="24" height="5" rx="2.5" fill="var(--tier-S)" />
      <rect x="4" y="13.5" width="17" height="5" rx="2.5" fill="var(--tier-B)" />
      <rect x="4" y="22" width="10" height="5" rx="2.5" fill="var(--tier-D)" />
    </svg>
  );
}

export function TopBar({ meta, universe, view, onView, onUniverse, drawerOpen, onDrawer }: {
  meta: Meta | null;
  universe: string | null;
  view: View;
  onView: (v: View) => void;
  onUniverse: (u: string) => void;
  drawerOpen: boolean;
  onDrawer: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const u = meta?.universes.find((x) => x.key === universe);
  const share = async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      window.prompt("Copy this link", window.location.href);
    }
  };

  return (
    <header className="topbar">
      <a className="brand" href="#/board" aria-label="Stock Tier List, board">
        <Logo />
        <span>Stock Tier List</span>
      </a>
      <nav className="tabs" aria-label="Views">
        {VIEWS.map((v, i) => {
          const on = v.id === view;
          return (
            <button
              key={v.id}
              type="button"
              className={`tab ${on ? "on" : ""}`}
              aria-current={on ? "page" : undefined}
              onClick={() => onView(v.id)}
              title={`${v.label} (${i + 1})`}
            >
              {on && <motion.span layoutId="tab-indicator" className="tab-indicator" transition={{ type: "spring", stiffness: 520, damping: 40 }} />}
              <span className="tab-label">{v.label}</span>
            </button>
          );
        })}
      </nav>
      <div className="topbar-right">
        <label className="select-wrap" title={u?.updated ? `Data ${ageText(u.updated)}` : undefined}>
          <span className="sr-only">Index</span>
          <select value={universe ?? ""} onChange={(e) => onUniverse(e.target.value)} disabled={!meta}>
            {meta?.universes.map((x) => (
              <option key={x.key} value={x.key} disabled={!x.available}>
                {x.label}{x.available ? "" : " (no data yet)"}
              </option>
            ))}
          </select>
        </label>
        <Magnetic>
          <ExpandButton
            icon={copied ? <Check size={16} /> : <Link2 size={16} />}
            label={copied ? "Link copied" : "Copy link"}
            forceOpen={copied}
            onClick={share}
            title="Copy a link to this exact view, stock and weighting"
          />
        </Magnetic>
        <button type="button" className="btn btn-ghost drawer-toggle" onClick={onDrawer} aria-expanded={drawerOpen} aria-controls="controls">
          <SlidersCloseIcon open={drawerOpen} />
          <span className="sr-only">{drawerOpen ? "Close controls" : "Filters and weights"}</span>
        </button>
      </div>
    </header>
  );
}
