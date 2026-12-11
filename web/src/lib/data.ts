import { useEffect, useState } from "react";

const BASE = `${import.meta.env.BASE_URL}data/`;
const cache = new Map<string, Promise<unknown>>();

export function fetchJSON<T>(path: string): Promise<T> {
  let p = cache.get(path);
  if (!p) {
    p = fetch(BASE + path).then((r) => {
      if (!r.ok) throw new Error(`${path}: ${r.status} ${r.statusText}`);
      return r.json();
    });
    p.catch(() => cache.delete(path)); // let a retry fetch again
    cache.set(path, p);
  }
  return p as Promise<T>;
}

export type Loadable<T> = { status: "loading" } | { status: "error"; error: string; retry: () => void } | { status: "ready"; data: T };

/** Fetch a JSON file; `path === null` means "nothing to load yet". */
export function useJSON<T>(path: string | null): Loadable<T> | null {
  const [state, setState] = useState<Loadable<T> | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!path) {
      setState(null);
      return;
    }
    let live = true;
    setState({ status: "loading" });
    fetchJSON<T>(path).then(
      (data) => live && setState({ status: "ready", data }),
      (e: Error) => live && setState({ status: "error", error: e.message, retry: () => setAttempt((a) => a + 1) }),
    );
    return () => {
      live = false;
    };
  }, [path, attempt]);
  return state;
}
