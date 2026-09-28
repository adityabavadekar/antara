/** Search-param parsing shared by the server pages and the client workspaces. */

export type SearchParams = Record<string, string | string[] | undefined>;

/** First value of each search param, as the server page received it. */
export function flatParams(sp: SearchParams): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(sp)) {
    const first = Array.isArray(v) ? v[0] : v;
    if (first !== undefined) out[k] = first;
  }
  return out;
}

export function intParam(v: string | undefined, allowed?: readonly number[]): number | null {
  if (v === undefined || v.trim() === "") return null;
  const n = Number(v);
  if (!Number.isInteger(n)) return null;
  if (allowed && !allowed.includes(n)) return null;
  return n;
}

export function oneOf<T extends string>(v: string | undefined, allowed: readonly T[]): T | null {
  return v !== undefined && (allowed as readonly string[]).includes(v) ? (v as T) : null;
}
