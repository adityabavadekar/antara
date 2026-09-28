"use client";

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";

import { probe, type Probe } from "@/lib/api";

export type PollState<T> = {
  /** Latest outcome; null until the first response. */
  result: Probe<T> | null;
  /** Last successful payload, kept while a later poll fails so the view does not blank. */
  last: T | null;
  updatedAt: number | null;
  loading: boolean;
  /** True while the tab is hidden and polling is suspended. */
  paused: boolean;
  refresh: () => void;
};

function subscribeVisibility(cb: () => void) {
  document.addEventListener("visibilitychange", cb);
  return () => document.removeEventListener("visibilitychange", cb);
}

/** Poll a GET endpoint every `intervalMs`, pausing while the tab is hidden and refreshing
 *  as soon as it is visible again. `intervalMs` 0 fetches once. */
export function usePoll<T>(path: string, intervalMs = 15_000): PollState<T> {
  const [result, setResult] = useState<Probe<T> | null>(null);
  const [last, setLast] = useState<T | null>(null);
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const hidden = useSyncExternalStore(subscribeVisibility, () => document.hidden, () => false);
  const ctl = useRef<AbortController | null>(null);
  const fetchedOnce = useRef(false);

  const run = useCallback(async () => {
    ctl.current?.abort();
    const c = new AbortController();
    ctl.current = c;
    setLoading(true);
    const r = await probe<T>(path, { signal: c.signal, timeoutMs: Math.max(5_000, intervalMs || 10_000) });
    if (c.signal.aborted) return;
    fetchedOnce.current = true;
    setResult(r);
    if (r.state === "ok") setLast(r.data);
    setUpdatedAt(Date.now());
    setLoading(false);
  }, [path, intervalMs]);

  useEffect(() => {
    if (hidden) return;
    // A one-shot fetch is not repeated when the tab comes back.
    if (!intervalMs && fetchedOnce.current) return;
    // Deferred a tick so the fetch is not a synchronous effect-driven render.
    const first = setTimeout(run, 0);
    const timer = intervalMs ? setInterval(run, intervalMs) : null;
    return () => {
      clearTimeout(first);
      if (timer) clearInterval(timer);
      ctl.current?.abort();
    };
  }, [run, intervalMs, hidden]);

  return { result, last, updatedAt, loading, paused: hidden, refresh: () => void run() };
}
