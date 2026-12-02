import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

const OPEN_MS = 450;
const CLOSE_MS = 160;

/**
 * Show `content` in a card after hovering (or focusing) `children` for a moment. The card stays while the
 * pointer is over it, closes on Escape or when the pointer leaves. `content` is only rendered when open.
 */
export default function HoverCard({ content, children, className = "" }: { content: () => ReactNode; children: ReactNode; className?: string }) {
  const anchor = useRef<HTMLDivElement>(null);
  const card = useRef<HTMLDivElement>(null);
  const timer = useRef<number>();
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);

  const clear = () => window.clearTimeout(timer.current);
  const show = useCallback(() => {
    clear();
    if (document.querySelector('[aria-label="Clients and topics"]')) return; // a topic picker is open
    timer.current = window.setTimeout(() => setOpen(true), OPEN_MS);
  }, []);
  const hide = useCallback(() => {
    clear();
    timer.current = window.setTimeout(() => setOpen(false), CLOSE_MS);
  }, []);
  useEffect(() => clear, []);
  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    const scroll = () => setOpen(false);
    window.addEventListener("keydown", esc);
    window.addEventListener("scroll", scroll, true);
    return () => {
      window.removeEventListener("keydown", esc);
      window.removeEventListener("scroll", scroll, true);
    };
  }, [open]);
  useLayoutEffect(() => {
    if (!open || !anchor.current) return setPos(null);
    const a = anchor.current.getBoundingClientRect();
    const w = 380;
    const h = card.current?.offsetHeight ?? 220;
    const left = Math.max(8, Math.min(a.left + 40, window.innerWidth - w - 12));
    const below = a.bottom + 6;
    const top = below + h > window.innerHeight - 8 ? Math.max(8, a.top - h - 6) : below;
    setPos({ left, top });
  }, [open]);

  return (
    <div
      ref={anchor}
      className={className}
      onMouseEnter={show}
      onMouseLeave={hide}
      onFocus={show}
      onBlur={(e) => !e.currentTarget.contains(e.relatedTarget as Node) && hide()}
    >
      {children}
      {open &&
        content() !== null &&
        createPortal(
          <div
            ref={card}
            role="tooltip"
            onMouseEnter={clear}
            onMouseLeave={hide}
            style={{ left: pos?.left ?? -9999, top: pos?.top ?? -9999, width: 380 }}
            className="fixed z-50 rounded-xl border border-slate-200 bg-white p-3.5 text-sm text-slate-700 shadow-xl dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200"
          >
            {content()}
          </div>,
          document.body,
        )}
    </div>
  );
}
