import { AnimatePresence, LayoutGroup, MotionConfig, motion } from "motion/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ControlPanel } from "./components/ControlPanel";
import { EASE_OUT, ToastProvider, useSpotlight, useToast } from "./components/fx";
import { TopBar } from "./components/TopBar";
import { ErrorState, Skeleton } from "./components/ui";
import { useJSON } from "./lib/data";
import { capBucket } from "./lib/format";
import { VIEWS, useRoute } from "./lib/route";
import { scoreUniverse, type ModelConfig } from "./lib/scoring";
import type { Meta, Scored, UniverseData, View, Weights } from "./lib/types";
import { BacktestView } from "./views/BacktestView";
import { Board } from "./views/Board";
import { MethodView } from "./views/MethodView";
import { SectorsView } from "./views/SectorsView";
import { StockView } from "./views/StockView";
import { TableView } from "./views/TableView";

export interface AppCtx {
  meta: Meta;
  data: UniverseData;
  scored: Scored[];
  shown: Scored[];
  weights: Weights;
  compare: string[];
  setCompare: (next: string[]) => void;
  addCompare: (t: string) => void;
  open: (t: string) => void;
  go: (v: View) => void;
  clearFilters: () => void;
  filtersActive: boolean;
}

const MAX_COMPARE = 4;

export default function App() {
  return (
    <MotionConfig reducedMotion="user">
      <ToastProvider>
        <Shell />
      </ToastProvider>
    </MotionConfig>
  );
}

function Shell() {
  useSpotlight();
  const toast = useToast();
  const [route, setRoute] = useRoute();
  const metaL = useJSON<Meta>("meta.json");
  const meta = metaL?.status === "ready" ? metaL.data : null;

  const universe = useMemo(() => {
    if (!meta) return null;
    const avail = meta.universes.filter((u) => u.available);
    return avail.find((u) => u.key === route.universe)?.key ?? avail[0]?.key ?? null;
  }, [meta, route.universe]);
  const dataL = useJSON<UniverseData>(universe ? `${universe}.json` : null);
  const data = dataL?.status === "ready" ? dataL.data : null;

  // Weights: the URL is the source of truth, so a custom ranking can be shared as a link.
  const factors = useMemo(() => (meta ? [...meta.compositeFactors, ...meta.potentialFactors] : []), [meta]);
  const weights = useMemo(() => Object.fromEntries(factors.map((f) => [f, route.weights[f] ?? 1])), [factors, route.weights]);
  const history = useRef<Weights[]>([]);
  const [canUndo, setCanUndo] = useState(false);
  const setWeights = useCallback((next: Weights, opts?: { snapshot?: boolean }) => {
    if (opts?.snapshot) {
      history.current.push(weights);
      if (history.current.length > 50) history.current.shift();
      setCanUndo(true);
    }
    setRoute({ weights: next }, { replace: true });
  }, [weights, setRoute]);
  const undoWeights = useCallback(() => {
    const prev = history.current.pop();
    setCanUndo(history.current.length > 0);
    if (prev) setRoute({ weights: prev }, { replace: true });
  }, [setRoute]);

  const [sectors, setSectors] = useState<string[]>([]);
  const [caps, setCaps] = useState<string[]>([]);
  const [compare, setCompare] = useState<string[]>([]);
  const [drawer, setDrawer] = useState(false);
  useEffect(() => {
    setSectors([]);
    setCaps([]);
    setCompare([]);
  }, [universe]);

  const cfg: ModelConfig | null = useMemo(() => meta && {
    compositeFactors: meta.compositeFactors, potentialFactors: meta.potentialFactors,
    tiers: meta.tiers, tierCuts: meta.tierCuts, minCoverage: meta.minCoverage,
  }, [meta]);
  const scored = useMemo(() => (data && cfg ? scoreUniverse(data.stocks, weights, cfg) : []), [data, cfg, weights]);
  const shown = useMemo(() => scored.filter((s) => (!sectors.length || sectors.includes(s.sector)) &&
    (!caps.length || caps.includes(capBucket(s.cap)))), [scored, sectors, caps]);

  // Slide direction follows the tab order.
  const order = VIEWS.findIndex((v) => v.id === route.view);
  const prevOrder = useRef(order);
  const dir = order === prevOrder.current ? 0 : order > prevOrder.current ? 1 : -1;
  useEffect(() => {
    prevOrder.current = order;
  }, [order]);
  // A new view or stock starts at the top, like a page.
  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, [route.view, route.ticker]);

  const go = useCallback((v: View) => setRoute({ view: v, ticker: v === "stock" ? route.ticker : null }), [setRoute, route.ticker]);
  const open = useCallback((t: string) => setRoute({ view: "stock", ticker: t }), [setRoute]);
  const addCompare = useCallback((t: string) => {
    setCompare((c) => {
      if (c.includes(t)) return c;
      if (c.length >= MAX_COMPARE) {
        toast(`Compare holds ${MAX_COMPARE} stocks. Remove one first.`);
        return c;
      }
      return [...c, t];
    });
  }, [toast]);
  const clearFilters = useCallback(() => {
    const before = { sectors, caps };
    setSectors([]);
    setCaps([]);
    toast("Filters cleared", () => {
      setSectors(before.sectors);
      setCaps(before.caps);
    });
  }, [sectors, caps, toast]);

  // Keyboard: 1-6 switch views, "/" searches (handled in Board), Esc closes the drawer.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (el.closest("input, textarea, select, [contenteditable]") || e.metaKey || e.ctrlKey || e.altKey) return;
      const n = Number(e.key);
      if (n >= 1 && n <= VIEWS.length) go(VIEWS[n - 1].id);
      if (e.key === "Escape") setDrawer(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go]);

  if (metaL?.status === "error") return <ErrorState message={`Couldn't load the data index (${metaL.error}).`} retry={metaL.retry} />;
  if (meta && !universe) {
    return <ErrorState message="No index has been exported yet. Run `python -m stockrank.export` after a refresh." />;
  }

  const ctx: AppCtx | null = meta && data ? {
    meta, data, scored, shown, weights, compare, setCompare, addCompare, open, go, clearFilters,
    filtersActive: sectors.length + caps.length > 0,
  } : null;

  return (
    <div className="app">
      <TopBar
        meta={meta}
        universe={universe}
        view={route.view}
        onView={go}
        onUniverse={(u) => setRoute({ universe: u, ticker: null, view: route.view === "stock" ? "board" : route.view })}
        drawerOpen={drawer}
        onDrawer={() => setDrawer((d) => !d)}
      />
      <div className="shell">
        <ControlPanel
          meta={meta}
          data={data}
          weights={weights}
          setWeights={setWeights}
          canUndo={canUndo}
          undo={undoWeights}
          sectors={sectors}
          setSectors={setSectors}
          caps={caps}
          setCaps={setCaps}
          shownCount={shown.length}
          totalCount={scored.length}
          open={drawer}
          onClose={() => setDrawer(false)}
        />
        <main className="main" id="main">
          {dataL?.status === "error" ? (
            <ErrorState message={`Couldn't load this index (${dataL.error}).`} retry={dataL.retry} />
          ) : !ctx ? (
            <Skeleton />
          ) : (
            <LayoutGroup>
              <AnimatePresence mode="wait" initial={false} custom={dir}>
                <motion.div
                  key={route.view}
                  custom={dir}
                  variants={{
                    enter: (d: number) => ({ opacity: 0, x: d * 28 }),
                    center: { opacity: 1, x: 0 },
                    exit: (d: number) => ({ opacity: 0, x: d * -20, transition: { duration: 0.12 } }),
                  }}
                  initial="enter"
                  animate="center"
                  exit="exit"
                  transition={{ duration: 0.3, ease: EASE_OUT }}
                  className="view"
                >
                  {route.view === "board" && <Board ctx={ctx} />}
                  {route.view === "table" && <TableView ctx={ctx} />}
                  {route.view === "sectors" && <SectorsView ctx={ctx} />}
                  {route.view === "stock" && <StockView ctx={ctx} ticker={route.ticker} />}
                  {route.view === "backtest" && <BacktestView ctx={ctx} />}
                  {route.view === "method" && <MethodView ctx={ctx} />}
                </motion.div>
              </AnimatePresence>
            </LayoutGroup>
          )}
          <footer className="footer">
            <p className="disclaimer">{meta?.disclaimer ?? "For educational and informational purposes only. Not investment advice."}</p>
            <p>
              Data from Yahoo Finance (unofficial), Finnhub, Financial Modeling Prep and Wikipedia; it can be delayed,
              incomplete or wrong. Rankings are computed in your browser from scores the Python engine exports nightly.
            </p>
          </footer>
        </main>
      </div>
    </div>
  );
}
