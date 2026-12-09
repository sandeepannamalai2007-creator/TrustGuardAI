import { useCallback, useEffect, useRef, useState } from "react";

export interface PollState<T> {
  data: T | undefined;
  error: Error | undefined;
  loading: boolean;          // true only until the first answer
  updatedAt: Date | undefined;
  refresh: () => void;
  setData: (next: T) => void;
}

/**
 * Fetch now, then every `intervalMs` while the tab is visible. Keeps the last good
 * data when a refresh fails, so a network blip shows an error banner, not a blank page.
 */
export function usePoll<T>(fetcher: (signal: AbortSignal) => Promise<T>, intervalMs: number, deps: unknown[] = []): PollState<T> {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<Error>();
  const [loading, setLoading] = useState(true);
  const [updatedAt, setUpdatedAt] = useState<Date>();
  const [tick, setTick] = useState(0);
  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;

  const refresh = useCallback(() => setTick((t) => t + 1), []);

  useEffect(() => {
    setLoading(true);
    setData(undefined);
  }, deps); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const run = async () => {
      if (document.visibilityState === "visible") {
        try {
          const result = await fetcherRef.current(controller.signal);
          setData(result);
          setError(undefined);
          setUpdatedAt(new Date());
        } catch (e) {
          if ((e as Error).name === "AbortError") return;
          setError(e as Error);
        } finally {
          if (!controller.signal.aborted) setLoading(false);
        }
      }
      if (!controller.signal.aborted) timer = setTimeout(run, intervalMs);
    };
    run();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [intervalMs, tick, ...deps]); // eslint-disable-line react-hooks/exhaustive-deps

  return { data, error, loading, updatedAt, refresh, setData };
}
