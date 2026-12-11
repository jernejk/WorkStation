import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";

export function useApi<T>(path: string | null, refreshMs = 0) {
  const pending = { path, data: null, error: null, loading: !!path };
  const [state, setState] = useState<{ path: string | null; data: T | null; error: string | null; loading: boolean }>(pending);
  // Discard the old result before a quick filter round trip can show it again.
  if (state.path !== path) setState(pending);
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
    // A retry without data goes back to loading. Keep rows mounted during a background refresh.
    setState((prev) => prev.error && prev.data === null ? { path, data: null, error: null, loading: true } : prev);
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

  return { data: state.data, error: state.error, loading: state.loading, reload: load };
}
