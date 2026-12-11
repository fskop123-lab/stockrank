import { ArrowDownRight, ArrowUpRight } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { AppCtx } from "../App";
import { CompareDock } from "../components/Compare";
import { EASE_OUT, NumberTicker, SearchClearIcon, usePointerFine } from "../components/fx";
import { Bar, Empty, PageHeader, Panel, TierBadge, TIER_VAR } from "../components/ui";
import { cap, TIER_SHARE } from "../lib/format";
import type { Scored, Tier } from "../lib/types";

interface Hover {
  s: Scored;
  rect: DOMRect;
}

export function Board({ ctx }: { ctx: AppCtx }) {
  const { meta, data, scored, shown } = ctx;
  const [query, setQuery] = useState("");
  const [hover, setHover] = useState<Hover | null>(null);
  const [dragging, setDragging] = useState<string | null>(null);
  const search = useRef<HTMLInputElement>(null);
  const dock = useRef<HTMLDivElement>(null);
  const hoverTimer = useRef(0);
  const fine = usePointerFine();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "/" && !(e.target as HTMLElement).closest("input, textarea, select")) {
        e.preventDefault();
        search.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const q = query.trim().toLowerCase();
  const matches = useMemo(() => {
    if (!q) return null;
    return new Set(shown.filter((s) => s.t.toLowerCase().startsWith(q) || s.name.toLowerCase().includes(q)).map((s) => s.t));
  }, [shown, q]);

  const byTier = useMemo(() => {
    const m = new Map<Tier, Scored[]>();
    for (const t of [...meta.tiers, "NR" as Tier]) m.set(t, []);
    for (const s of shown) m.get(s.tier)!.push(s);
    return m; // already in rank order
  }, [shown, meta.tiers]);

  const nRated = scored.filter((s) => s.tier !== "NR").length;
  const custom = Object.values(ctx.weights).some((w) => w !== 1);

  const showPreview = (s: Scored, el: HTMLElement) => {
    window.clearTimeout(hoverTimer.current);
    hoverTimer.current = window.setTimeout(() => setHover({ s, rect: el.getBoundingClientRect() }), 260);
  };
  const hidePreview = () => {
    window.clearTimeout(hoverTimer.current);
    setHover(null);
  };

  const dropOnDock = (x: number, y: number) => {
    const r = dock.current?.getBoundingClientRect();
    return !!r && x >= r.left && x <= r.right && y >= r.top && y <= r.bottom;
  };

  return (
    <div className="board">
      <PageHeader
        title={`${data.label} tier list`}
        sub={
          <>
            {nRated} stocks ranked. Click a ticker to see why it's there.
            {custom && <span className="tag">custom weights</span>}
          </>
        }
      >
        <label className="search">
          <span className="sr-only">Find a stock</span>
          <input
            ref={search}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && matches?.size) ctx.open([...matches][0]);
              if (e.key === "Escape") setQuery("");
            }}
            placeholder="Find a ticker or company"
            aria-describedby="search-hint"
          />
          <button type="button" className="search-icon" onClick={() => (query ? setQuery("") : search.current?.focus())} aria-label={query ? "Clear search" : "Search"}>
            <SearchClearIcon active={!!query} />
          </button>
          <kbd id="search-hint" aria-hidden={!!query} className={query ? "hide" : ""}>/</kbd>
        </label>
      </PageHeader>

      {shown.length === 0 ? (
        <Empty title="No stocks match these filters">
          <button type="button" className="btn btn-secondary" onClick={ctx.clearFilters}>Clear filters</button>
        </Empty>
      ) : (
        <div className="tiers" onPointerLeave={hidePreview}>
          {[...byTier].map(([tier, list]) => {
            if (tier === "NR" && !list.length) return null;
            return (
              <section key={tier} className="tier-row spot" style={{ "--c": TIER_VAR(tier) } as React.CSSProperties} aria-label={`Tier ${tier}`}>
                <div className="tier-tile">
                  <span className="tier-letter">{tier}</span>
                  <span className="tier-meta" title={TIER_SHARE[tier]}>
                    <NumberTicker value={list.length} />
                  </span>
                  
                </div>
                <div className="chips">
                  {list.length === 0 && <span className="chips-empty">None after filters</span>}
                  {list.map((s) => {
                    const dim = matches && !matches.has(s.t);
                    const hit = matches?.has(s.t);
                    return (
                      <motion.button
                        key={s.t}
                        layoutId={`chip-${s.t}`}
                        layout="position"
                        type="button"
                        className={`chip ${hit ? "hit" : ""} ${ctx.compare.includes(s.t) ? "in-compare" : ""} ${dragging === s.t ? "dragging" : ""}`}
                        animate={{ opacity: dim ? 0.22 : 1 }}
                        transition={{ layout: { type: "spring", stiffness: 380, damping: 34 }, opacity: { duration: 0.18 } }}
                        drag={fine}
                        dragSnapToOrigin
                        dragElastic={0.9}
                        whileDrag={{ scale: 1.1, zIndex: 60, boxShadow: "0 12px 32px rgba(0,0,0,.5)" }}
                        onDragStart={() => {
                          hidePreview();
                          setDragging(s.t);
                        }}
                        onDragEnd={(e) => {
                          const p = e as PointerEvent;
                          if (dropOnDock(p.clientX, p.clientY)) ctx.addCompare(s.t);
                          // let the click that follows a drag be ignored
                          window.setTimeout(() => setDragging(null), 0);
                        }}
                        onClick={() => dragging !== s.t && ctx.open(s.t)}
                        onPointerEnter={(e) => e.pointerType === "mouse" && !dragging && showPreview(s, e.currentTarget)}
                        onPointerLeave={hidePreview}
                        onFocus={(e) => showPreview(s, e.currentTarget)}
                        onBlur={hidePreview}
                        onKeyDown={(e) => {
                          if (e.key.toLowerCase() === "c") ctx.addCompare(s.t);
                        }}
                        aria-label={`${s.t}, ${s.name}, tier ${s.tier}${s.rank ? `, rank ${s.rank}` : ""}. Enter opens it, C adds it to compare.`}
                      >
                        {s.t}
                      </motion.button>
                    );
                  })}
                </div>
              </section>
            );
          })}
        </div>
      )}

      {ctx.data.movers.from && <Movers ctx={ctx} />}

      {createPortal(<AnimatePresence>{hover && <Preview key={hover.s.t} hover={hover} />}</AnimatePresence>, document.body)}
      <CompareDock ctx={ctx} dockRef={dock} dragging={!!dragging} />
    </div>
  );
}

function Preview({ hover }: { hover: Hover }) {
  const { s, rect } = hover;
  const width = 300;
  const below = rect.bottom + 230 < window.innerHeight;
  const left = Math.min(Math.max(12, rect.left + rect.width / 2 - width / 2), window.innerWidth - width - 12);
  const top = below ? rect.bottom + 8 : rect.top - 8;
  return (
    <motion.div
      className="preview"
      role="tooltip"
      style={{ left, top, width, translateY: below ? 0 : "-100%", transformOrigin: `${rect.left + rect.width / 2 - left}px ${below ? "0%" : "100%"}` }}
      initial={{ opacity: 0, scale: 0.92, clipPath: "inset(0 0 60% 0 round 12px)" }}
      animate={{ opacity: 1, scale: 1, clipPath: "inset(0 0 0% 0 round 12px)" }}
      exit={{ opacity: 0, scale: 0.97, transition: { duration: 0.1 } }}
      transition={{ duration: 0.26, ease: EASE_OUT }}
    >
      <div className="preview-head">
        <div>
          <strong>{s.t}</strong> <span className="muted">{s.name}</span>
          <div className="preview-sub">{s.sector} · {cap(s.cap)}</div>
        </div>
        <TierBadge tier={s.tier} />
      </div>
      <p className="preview-reason">{s.reason}</p>
      <div className="preview-bars">
        <span>Composite</span>
        <Bar value={s.compPct} color="var(--text)" />
        <b>{s.compPct === null ? "—" : Math.round(s.compPct * 100)}</b>
        <span>Potential</span>
        <Bar value={s.potPct} color="var(--text)" delay={0.05} />
        <b>{s.potPct === null ? "—" : Math.round(s.potPct * 100)}</b>
      </div>
      <p className="preview-hint">{s.rank ? `Rank ${s.rank} of ${s.nRated} · ` : ""}Click to open, drag to compare</p>
    </motion.div>
  );
}

function Movers({ ctx }: { ctx: AppCtx }) {
  const m = ctx.data.movers;
  return (
    <Panel title="Biggest movers" aside={m.from ? <span className="muted">{m.from} → {m.to}, equal weights</span> : null} className="movers">
      {!m.from ? (
        <p className="muted">
          Shows up after the second nightly refresh, when there are two days of tiers to compare.
        </p>
      ) : m.items.length === 0 ? (
        <p className="muted">No stock changed tier between the last two refreshes.</p>
      ) : (
        <ul className="mover-list">
          {m.items.slice(0, 18).map((x) => (
            <li key={x.t}>
              <button type="button" className="mover" onClick={() => ctx.open(x.t)}>
                {x.steps > 0 ? <ArrowUpRight size={14} className="up" /> : <ArrowDownRight size={14} className="down" />}
                <strong>{x.t}</strong>
                <TierBadge tier={x.from} size="sm" />
                <span className="muted">→</span>
                <TierBadge tier={x.to} size="sm" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
