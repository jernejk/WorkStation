import { useLayoutEffect, useRef, type KeyboardEvent } from "react";

const stack: HTMLElement[] = [];
const controls = "button, a[href], input, select, textarea, summary, [tabindex]";

// WebKit doesn't focus a clicked button. Remember it just for the click that opens a dialog.
let clicked: HTMLElement | null = null;
document.addEventListener("click", event => {
  clicked = event.target instanceof Element ? event.target.closest<HTMLElement>(controls) : null;
  window.setTimeout(() => { clicked = null; }, 0);
}, true);

function tabbable(panel: HTMLElement) {
  return Array.from(panel.querySelectorAll<HTMLElement>(controls)).filter(el =>
    el.tabIndex >= 0 && !el.matches(":disabled") && !el.closest("[inert]") &&
    el.getClientRects().length && getComputedStyle(el).visibility !== "hidden");
}

/** Keep the top dialog in charge of the keyboard, even when a control disappears during a refresh. */
export function useDialog(open: boolean, close: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  const dismiss = useRef(close);
  dismiss.current = close;
  useLayoutEffect(() => {
    const panel = ref.current;
    if (!open || !panel) return;
    const returnTo = clicked ?? (document.activeElement instanceof HTMLElement ? document.activeElement : null);
    stack.push(panel);
    panel.focus({ preventScroll: true });
    const keys = (e: globalThis.KeyboardEvent) => {
      if (stack[stack.length - 1] !== panel || e.isComposing || e.defaultPrevented) return;
      // Schedule and other independent portals handle their own keyboard input.
      const owner = document.activeElement?.closest('[role="dialog"]');
      if (owner && owner !== panel) return;
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopImmediatePropagation();
        if (!e.repeat) dismiss.current();
      } else if (e.key === "Tab") {
        // WebKit can skip buttons entirely on plain Tab. Move explicitly on every step.
        e.preventDefault();
        const items = tabbable(panel);
        const i = items.findIndex(el => el === document.activeElement);
        const next = e.shiftKey ? (i <= 0 ? items.length - 1 : i - 1) : i + 1;
        (items[next] ?? items[0] ?? panel).focus();
      }
    };
    document.addEventListener("keydown", keys, true);
    return () => {
      document.removeEventListener("keydown", keys, true);
      const wasTop = stack[stack.length - 1] === panel;
      stack.splice(stack.indexOf(panel), 1);
      if (!wasTop) return;
      const parent = stack[stack.length - 1];
      if (returnTo?.isConnected && (!parent || parent.contains(returnTo))) returnTo.focus({ preventScroll: true });
      else parent?.focus({ preventScroll: true });
    };
  }, [open]);

  return { ref, tabIndex: -1, onKeyDown: (event: KeyboardEvent) => event.stopPropagation() };
}
