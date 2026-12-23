import { useCallback, useEffect, useRef, useState } from "react";
import { api, NoAnswer } from "../api/client";

type State<T> = { path: string | null; data: T | null; error: string | null; loading: boolean; loadedAt: string | null };

/** Seconds before each new try while WorkStation isn't answering. The last one repeats. */
const WAITS = [5, 10, 20, 30];

/**
 * Read `path`, and again every `refreshMs` while the window is showing. What was last read stays when a later read
 * fails. While WorkStation isn't answering, it keeps trying by itself.
 */
export function useApi<T>(path: string | null, refreshMs = 0) {
  const empty: State<T> = { path, data: null, error: null, loading: !!path, loadedAt: null };
  const [state, setState] = useState(empty);
  const currentPath = useRef(path);
  currentPath.current = path;
  const every = useRef(refreshMs);
  every.current = refreshMs;
  const mounted = useRef(true);
  const asked = useRef<Promise<void> | null>(null);
  const request = useRef<AbortController | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>();
  const due = useRef(false); // a refresh came up while the window was hidden
  const misses = useRef(0);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  const load = useCallback((): Promise<void> => {
    // A global Undo can retain a reload callback from the page it originally changed.
    if (!path || !mounted.current || currentPath.current !== path) return Promise.resolve();
    const read = async () => {
      clearTimeout(timer.current);
      due.current = false;
      request.current?.abort();
      const mine = new AbortController();
      request.current = mine;
      let wait = 0;
      try {
        const data = await api.get<T>(path, mine.signal);
        if (request.current !== mine) return;
        misses.current = 0;
        setState({ path, data, error: null, loading: false, loadedAt: new Date().toISOString() });
      } catch (e) {
        if (request.current !== mine) return;
        setState((was) => ({ ...(was.path === path ? was : empty), error: (e as Error).message, loading: false }));
        if (e instanceof NoAnswer && !e.slow) wait = WAITS[Math.min(misses.current++, WAITS.length - 1)] * 1000;
      }
      // Slow responses finish before the next refresh is set, so refreshes never overlap.
      wait ||= every.current;
      if (wait) timer.current = setTimeout(() => { if (document.hidden) due.current = true; else void load(); }, wait);
    };
    // A page that opens after a change asks twice in the same moment. One request answers both.
    return (asked.current ??= Promise.resolve().then(() => { asked.current = null; return read(); }));
  }, [path]);

  useEffect(() => {
    const shown = () => { if (!document.hidden && due.current) void load(); };
    document.addEventListener("visibilitychange", shown);
    misses.current = 0;
    if (!path) setState((was) => (was.path ? empty : was)); // nothing to show, now or when the same path comes back
    void load();
    return () => {
      document.removeEventListener("visibilitychange", shown);
      clearTimeout(timer.current);
      due.current = false;
      asked.current = null; // the next path asks for itself
      request.current?.abort();
      request.current = null;
    };
  }, [load, refreshMs]);

  // Never show the previous route's rows with the new route's mutation controls.
  const visible = state.path === path ? state : empty;
  return { data: visible.data, error: visible.error, loading: visible.loading, loadedAt: visible.loadedAt, reload: load };
}
