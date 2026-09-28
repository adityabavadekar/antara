/** View state lives in the URL; `history.replaceState` integrates with Next's `useSearchParams`. */

export type SearchParams = Record<string, string | string[] | undefined>;

export function firstParam(sp: SearchParams | undefined, key: string): string | undefined {
  const v = sp?.[key];
  return Array.isArray(v) ? v[0] : v;
}

/** Comma-separated list param (`?sensors=goes19,insat3ds`); empty when absent. */
export function listParam(sp: SearchParams | undefined, key: string): string[] {
  const v = firstParam(sp, key);
  return v ? v.split(",").map((s) => s.trim()).filter(Boolean) : [];
}

/** Replace the given keys in the current URL; null or empty removes a key. */
export function setUrlParams(updates: Record<string, string | string[] | null | undefined>): void {
  if (typeof window === "undefined") return;
  const url = new URL(window.location.href);
  for (const [k, v] of Object.entries(updates)) {
    const value = Array.isArray(v) ? v.join(",") : v;
    if (value) url.searchParams.set(k, value);
    else url.searchParams.delete(k);
  }
  window.history.replaceState(window.history.state, "", `${url.pathname}${url.search}${url.hash}`);
}
