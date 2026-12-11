export const pct0 = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${Math.round(v * 100)}`);

export function money(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined) return "—";
  return `$${v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}

export function cap(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  if (v >= 1e12) return `$${(v / 1e12).toFixed(2)}T`;
  if (v >= 1e9) return `$${(v / 1e9).toFixed(1)}B`;
  return `$${(v / 1e6).toFixed(0)}M`;
}

export function signedPct(v: number | null | undefined, digits = 1): string {
  if (v === null || v === undefined) return "—";
  return `${v >= 0 ? "+" : "−"}${Math.abs(v * 100).toFixed(digits)}%`;
}

export function ordinal(n: number): string {
  const s = n % 100 >= 10 && n % 100 <= 20 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th";
  return `${n}${s}`;
}

/** "Dec 10, 8:07 PM ET · 3h ago" from an ISO UTC timestamp. */
export function ageText(iso: string | undefined): string {
  if (!iso) return "never";
  const t = new Date(iso);
  if (Number.isNaN(t.getTime())) return "unknown";
  const hours = (Date.now() - t.getTime()) / 3.6e6;
  const local = t.toLocaleString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  const ago = hours < 1 ? "just now" : hours < 48 ? `${Math.round(hours)}h ago` : `${Math.round(hours / 24)} days ago`;
  return `${local} ET · ${ago}`;
}

export const CAP_BUCKETS: [string, number, number][] = [
  ["Mega", 200e9, Infinity],
  ["Large", 10e9, 200e9],
  ["Mid", 2e9, 10e9],
  ["Small", 0, 2e9],
];

export function capBucket(v: number | null): string {
  if (v === null) return "Unknown";
  return CAP_BUCKETS.find(([, lo, hi]) => v >= lo && v < hi)?.[0] ?? "Unknown";
}

export const TIER_SHARE: Record<string, string> = {
  S: "Top 5%",
  A: "Next 15%",
  B: "Next 30%",
  C: "Next 30%",
  D: "Next 15%",
  F: "Bottom 5%",
  NR: "Not rated",
};
