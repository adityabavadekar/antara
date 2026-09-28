"use client";

import { useEffect } from "react";

/** Mirrors view state into the query string with replaceState, so the address bar is always a
 *  shareable link to the current view without adding a history entry per change. Next.js
 *  keeps `useSearchParams` in sync with native history calls. */
export function useUrlState(params: Record<string, string | number | null | undefined>) {
  const key = JSON.stringify(params);
  useEffect(() => {
    const entries = JSON.parse(key) as Record<string, string | number | null>;
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(entries)) {
      if (v !== null && v !== undefined && v !== "") qs.set(k, String(v));
    }
    const s = qs.toString();
    const next = `${window.location.pathname}${s ? `?${s}` : ""}`;
    if (next !== `${window.location.pathname}${window.location.search}`) {
      window.history.replaceState(null, "", next);
    }
  }, [key]);
}
