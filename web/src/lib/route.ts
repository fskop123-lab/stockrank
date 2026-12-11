/**
 * All shareable state lives in the URL hash, so any view, stock or custom weighting can be linked:
 *   #/stock/NVDA?u=sp500&w=momentum:3,value:0
 */
import { useCallback, useSyncExternalStore } from "react";
import type { View, Weights } from "./types";

export const VIEWS: { id: View; label: string }[] = [
  { id: "board", label: "Board" },
  { id: "table", label: "Table" },
  { id: "sectors", label: "Sectors" },
  { id: "stock", label: "Stock" },
  { id: "backtest", label: "Backtest" },
  { id: "method", label: "Method" },
];

export interface Route {
  view: View;
  ticker: string | null;
  universe: string | null;
  weights: Weights;
}

export function parseHash(hash: string): Route {
  const [path, query = ""] = hash.replace(/^#/, "").split("?");
  const parts = path.split("/").filter(Boolean);
  const view = (VIEWS.find((v) => v.id === parts[0])?.id ?? "board") as View;
  const q = new URLSearchParams(query);
  const weights: Weights = {};
  for (const pair of (q.get("w") ?? "").split(",")) {
    const [k, v] = pair.split(":");
    const n = Number(v);
    if (k && Number.isFinite(n) && n >= 0 && n <= 3) weights[k] = n;
  }
  return { view, ticker: view === "stock" ? decodeURIComponent(parts[1] ?? "") || null : null, universe: q.get("u"), weights };
}

export function buildHash(r: Route): string {
  const path = r.view === "stock" && r.ticker ? `/stock/${encodeURIComponent(r.ticker)}` : `/${r.view}`;
  const q = new URLSearchParams();
  if (r.universe) q.set("u", r.universe);
  const w = Object.entries(r.weights)
    .filter(([, v]) => v !== 1)
    .map(([k, v]) => `${k}:${v}`)
    .join(",");
  if (w) q.set("w", w);
  const qs = q.toString().replace(/%3A/g, ":").replace(/%2C/g, ",");
  return `#${path}${qs ? `?${qs}` : ""}`;
}

function subscribe(cb: () => void) {
  window.addEventListener("hashchange", cb);
  return () => window.removeEventListener("hashchange", cb);
}

export function useRoute(): [Route, (next: Partial<Route>, opts?: { replace?: boolean }) => void] {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash);
  const route = parseHash(hash);
  const set = useCallback((next: Partial<Route>, opts?: { replace?: boolean }) => {
    const cur = parseHash(window.location.hash);
    const h = buildHash({ ...cur, ...next });
    if (h === window.location.hash) return;
    if (opts?.replace) {
      history.replaceState(null, "", h);
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    } else {
      window.location.hash = h;
    }
  }, []);
  return [route, set];
}
