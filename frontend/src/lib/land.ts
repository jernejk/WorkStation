import { useEffect } from "react";

/**
 * Once `ready`, scroll to the element `find` returns (focusing it if it's an input). Cards above it can finish
 * loading later and push it down, so it's kept in view for a moment, unless I scroll or type first.
 */
export function useLandOn(ready: boolean, find: () => Element | null, block: ScrollLogicalPosition = "start") {
  useEffect(() => {
    if (!ready) return;
    const el = find();
    if (!el) return;
    if (el instanceof HTMLInputElement) el.focus({ preventScroll: true });
    const land = () => el.scrollIntoView({ block });
    land();
    const timers = [300, 800, 1600].map((ms) => window.setTimeout(land, ms));
    const stop = () => timers.forEach(clearTimeout);
    const events = ["wheel", "touchstart", "keydown", "mousedown"];
    events.forEach((e) => window.addEventListener(e, stop, { once: true, passive: true }));
    return () => {
      stop();
      events.forEach((e) => window.removeEventListener(e, stop));
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready]);
}

/** The element a link's #hash points at, if any. */
export const hashTarget = () => (window.location.hash ? document.getElementById(decodeURIComponent(window.location.hash.slice(1))) : null);
