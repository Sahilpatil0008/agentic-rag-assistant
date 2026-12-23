import { useCallback, useEffect, useRef, useState } from "react";

/** Load data, reload on demand, and poll while `pollWhile` returns true for the latest value. */
export function useAsync<T>(load: () => Promise<T>, deps: unknown[] = [], pollWhile?: (value: T) => boolean, intervalMs = 1500) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const latest = useRef(0);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const fn = useCallback(load, deps);
  const reload = useCallback(async () => {
    const ticket = ++latest.current;
    try {
      const value = await fn();
      if (ticket === latest.current) { setData(value); setError(""); }
    } catch (e) {
      if (ticket === latest.current) setError((e as Error).message);
    }
  }, [fn]);
  useEffect(() => { void reload(); return () => { latest.current++; }; }, [reload]);
  const polling = data !== null && !!pollWhile?.(data);
  useEffect(() => {
    if (!polling) return;
    const id = setInterval(reload, intervalMs);
    return () => clearInterval(id);
  }, [polling, reload, intervalMs]);
  return { data, error, reload, setError };
}
