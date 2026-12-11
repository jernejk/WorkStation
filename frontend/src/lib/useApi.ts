import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";

export function useApi<T>(path: string | null, refreshMs = 0) {
  const pending = { path, data: null, error: null, loading: !!path };
  const [state, setState] = useState<{ path: string | null; data: T | null; error: string | null; loading: boolean }>(pending);
  const currentPath = useRef(path);
  currentPath.current = path;
  const request = useRef(0);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; request.current += 1; };
  }, []);

  const load = useCallback(async () => {
    // A global Undo can retain a reload callback from the page it originally changed.
    if (!path || !mounted.current || currentPath.current !== path) return;
    const generation = ++request.current;
    const current = () => mounted.current && currentPath.current === path && generation === request.current;
    // Forget the old result even if a filter quickly switches back. Keep rows mounted on refresh.
    setState((prev) => prev.path !== path || (prev.error !== null && prev.data === null)
      ? { path, data: null, error: null, loading: true } : prev);
    try {
      const data = await api.get<T>(path);
      if (current()) setState({ path, data, error: null, loading: false });
    } catch (e) {
      if (current()) setState((previous) => ({ path, data: previous.path === path ? previous.data : null,
        error: (e as Error).message, loading: false }));
    }
  }, [path]);

  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    // Slow responses must finish before another poll invalidates their generation.
    const poll = async () => {
      await load();
      if (!stopped && refreshMs) timer = setTimeout(poll, refreshMs);
    };
    void poll();
    return () => { stopped = true; clearTimeout(timer); };
  }, [load, refreshMs]);

  // Never show the previous route's rows with the new route's mutation controls.
  const visible = state.path === path ? state : pending;
  return { data: visible.data, error: visible.error, loading: visible.loading, reload: load };
}
