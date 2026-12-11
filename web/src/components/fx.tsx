/**
 * Small motion primitives shared by every view. Every animation is a spring or a short tween that
 * retargets from wherever it is, so a new value mid-flight never jumps (interruptible by default).
 * MotionConfig reducedMotion="user" in App turns spatial motion off for people who ask for that.
 */
import { AnimatePresence, motion, useMotionValue, useReducedMotion, useSpring, useTransform } from "motion/react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type ReactNode,
} from "react";

export const EASE_OUT = [0.16, 1, 0.3, 1] as const;

/* ------------------------------------------------------------ number counter */

export function NumberTicker({ value, format = (v) => Math.round(v).toString(), className }: {
  value: number | null;
  format?: (v: number) => string;
  className?: string;
}) {
  const reduce = useReducedMotion();
  const mv = useSpring(value ?? 0, { stiffness: 140, damping: 24, mass: 0.6 });
  const text = useTransform(mv, (v) => format(v));
  useEffect(() => {
    if (value === null) return;
    if (reduce) mv.jump(value);
    else mv.set(value);
  }, [value, reduce, mv]);
  if (value === null) return <span className={className}>—</span>;
  return <motion.span className={className}>{text}</motion.span>;
}

/* ---------------------------------------------------------- magnetic button */

export function Magnetic({ children, strength = 0.28, className }: { children: ReactNode; strength?: number; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const x = useSpring(0, { stiffness: 260, damping: 18 });
  const y = useSpring(0, { stiffness: 260, damping: 18 });
  const reduce = useReducedMotion();
  return (
    <motion.span
      ref={ref}
      className={`magnetic ${className ?? ""}`}
      style={{ x, y }}
      onPointerMove={(e) => {
        if (reduce || e.pointerType !== "mouse" || !ref.current) return;
        const r = ref.current.getBoundingClientRect();
        x.set((e.clientX - (r.left + r.width / 2)) * strength);
        y.set((e.clientY - (r.top + r.height / 2)) * strength);
      }}
      onPointerLeave={() => {
        x.set(0);
        y.set(0);
      }}
    >
      {children}
    </motion.span>
  );
}

/* ----------------------------------------------------------- button press */

type BtnProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "ghost"; size?: "sm" | "md" };

export function Button({ variant = "secondary", size = "md", className, children, ...rest }: BtnProps) {
  return (
    <button {...rest} className={`btn btn-${variant} btn-${size} ${className ?? ""}`}>
      {children}
    </button>
  );
}

/* --------------------------------------------------------- expanding button */

/** Icon-only at rest; the label slides out on hover, focus, or while `forceOpen` (e.g. "Copied"). */
export function ExpandButton({ icon, label, onClick, forceOpen, title, className }: {
  icon: ReactNode;
  label: string;
  onClick?: () => void;
  forceOpen?: boolean;
  title?: string;
  className?: string;
}) {
  const [hover, setHover] = useState(false);
  const open = hover || !!forceOpen;
  return (
    <motion.button
      type="button"
      layout
      className={`btn btn-ghost btn-expand ${className ?? ""}`}
      onClick={onClick}
      onHoverStart={() => setHover(true)}
      onHoverEnd={() => setHover(false)}
      onFocus={() => setHover(true)}
      onBlur={() => setHover(false)}
      aria-label={label}
      title={title}
      transition={{ layout: { duration: 0.22, ease: EASE_OUT } }}
    >
      <motion.span layout="position" className="btn-expand-icon">{icon}</motion.span>
      <AnimatePresence initial={false} mode="popLayout">
        {open && (
          <motion.span
            key={label}
            className="btn-expand-label"
            initial={{ opacity: 0, x: -6, filter: "blur(4px)" }}
            animate={{ opacity: 1, x: 0, filter: "blur(0px)" }}
            exit={{ opacity: 0, x: -4, filter: "blur(4px)", transition: { duration: 0.1 } }}
            transition={{ duration: 0.2, ease: EASE_OUT }}
          >
            {label}
          </motion.span>
        )}
      </AnimatePresence>
    </motion.button>
  );
}

/* ------------------------------------------------------------ icon morphs */

const T = { duration: 0.28, ease: EASE_OUT };

/** Sort direction: a chevron whose two strokes swing between pointing down and up. */
export function SortIcon({ dir, size = 14 }: { dir: "asc" | "desc" | null; size?: number }) {
  const d = dir ?? "desc";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden className={`sort-icon ${dir ? "on" : ""}`}>
      <motion.path
        initial={false}
        animate={{ d: d === "desc" ? "M4 6 L8 10 L12 6" : "M4 10 L8 6 L12 10" }}
        transition={T}
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/** Magnifier that morphs into an X when there is text to clear. */
export function SearchClearIcon({ active, size = 16 }: { active: boolean; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden>
      <motion.path
        initial={false}
        animate={{ d: active ? "M4 4 L12 12" : "M10.5 10.5 L14 14" }}
        transition={T}
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <motion.path
        initial={false}
        animate={{ d: active ? "M12 4 L4 12" : "M7 2.5 A4.5 4.5 0 1 1 6.99 2.5" }}
        transition={T}
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </svg>
  );
}

/** Three slider rails that fold into an X (opens and closes the controls drawer). */
export function SlidersCloseIcon({ open, size = 18 }: { open: boolean; size?: number }) {
  const lines = open
    ? ["M4 4 L14 14", "M9 9 L9 9", "M14 4 L4 14"]
    : ["M3 5 L15 5", "M3 9 L15 9", "M3 13 L15 13"];
  const knobs = open ? [9, 9, 9] : [6, 12, 8];
  return (
    <svg width={size} height={size} viewBox="0 0 18 18" fill="none" aria-hidden>
      {lines.map((d, i) => (
        <motion.path key={i} initial={false} animate={{ d, opacity: open && i === 1 ? 0 : 1 }} transition={T}
          stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      ))}
      {[5, 9, 13].map((cy, i) => (
        <motion.circle key={i} initial={false} animate={{ cx: knobs[i], r: open ? 0 : 1.9 }} cy={cy} transition={T}
          fill="var(--bg)" stroke="currentColor" strokeWidth="1.6" />
      ))}
    </svg>
  );
}

/* --------------------------------------------------------- mouse spotlight */

/** One delegated listener: any element with class "spot" gets --mx/--my at the pointer. */
export function useSpotlight() {
  useEffect(() => {
    let raf = 0;
    const onMove = (e: PointerEvent) => {
      if (e.pointerType !== "mouse") return;
      const el = (e.target as Element | null)?.closest?.(".spot") as HTMLElement | null;
      if (!el) return;
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        const r = el.getBoundingClientRect();
        el.style.setProperty("--mx", `${e.clientX - r.left}px`);
        el.style.setProperty("--my", `${e.clientY - r.top}px`);
      });
    };
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => {
      window.removeEventListener("pointermove", onMove);
      cancelAnimationFrame(raf);
    };
  }, []);
}

/* ------------------------------------------------------------- undo toast */

interface ToastSpec {
  id: number;
  message: string;
  undo?: () => void;
}
const ToastCtx = createContext<(message: string, undo?: () => void) => void>(() => {});
export const useToast = () => useContext(ToastCtx);

const TOAST_MS = 6000;

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<ToastSpec | null>(null);
  const timer = useRef<number>(0);
  const show = useCallback((message: string, undo?: () => void) => {
    window.clearTimeout(timer.current);
    const id = Date.now();
    setToast({ id, message, undo });
    timer.current = window.setTimeout(() => setToast((t) => (t?.id === id ? null : t)), TOAST_MS);
  }, []);
  return (
    <ToastCtx.Provider value={show}>
      {children}
      <div className="toast-region" aria-live="polite">
        <AnimatePresence mode="popLayout">
          {toast && (
            <motion.div
              key={toast.id}
              className="toast"
              layout
              initial={{ opacity: 0, y: 24, scale: 0.96 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 12, scale: 0.98, transition: { duration: 0.14 } }}
              transition={{ type: "spring", stiffness: 420, damping: 32 }}
            >
              <span>{toast.message}</span>
              {toast.undo && (
                <button
                  type="button"
                  className="toast-undo"
                  onClick={() => {
                    toast.undo?.();
                    setToast(null);
                  }}
                >
                  Undo
                </button>
              )}
              <motion.span
                className="toast-timer"
                initial={{ scaleX: 1 }}
                animate={{ scaleX: 0 }}
                transition={{ duration: TOAST_MS / 1000, ease: "linear" }}
              />
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </ToastCtx.Provider>
  );
}

/* ------------------------------------------------------------- misc hooks */

export function usePointerFine(): boolean {
  const [fine, setFine] = useState(() => typeof window !== "undefined" && window.matchMedia("(pointer: fine)").matches);
  useEffect(() => {
    const mq = window.matchMedia("(pointer: fine)");
    const on = () => setFine(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return fine;
}

export function useMotionPointer() {
  const x = useMotionValue(0);
  const y = useMotionValue(0);
  return { x, y };
}
