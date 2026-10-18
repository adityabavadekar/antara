/** Countries in a crop: border lines over the frame, flags and a lookup for the hover readout. */

export type Places = {
  countries: { name: string; iso2: string | null; share: number }[];
  grid: number[][];
  grid_size: number;
  borders: number[][][];
  water_share: number;
  source: string;
};

export function flag(iso2: string | null | undefined): string {
  if (!iso2 || !/^[A-Z]{2}$/.test(iso2)) return "";
  return String.fromCodePoint(...[...iso2].map((c) => 0x1f1e6 + c.charCodeAt(0) - 65));
}

/** Country under image pixel (x, y) of a `w` x `h` frame, or null over water or space. */
export function countryAt(places: Places | null | undefined, x: number, y: number, w: number, h: number) {
  if (!places) return null;
  const n = places.grid_size;
  const i = Math.min(n - 1, Math.max(0, Math.floor((y / h) * n)));
  const j = Math.min(n - 1, Math.max(0, Math.floor((x / w) * n)));
  const k = places.grid[i]?.[j] ?? -1;
  return k >= 0 ? (places.countries[k] ?? null) : null;
}

/** Borders and coastlines in crop pixels; drawn inside the zoom layer so they pan with the image. */
export function BordersLayer({ places, size }: { places: Places; size: number }) {
  const d = places.borders
    .map((line) => line.map(([x, y], i) => `${i ? "L" : "M"}${x},${y}`).join(""))
    .join("");
  return (
    <svg
      aria-hidden
      viewBox={`0 0 ${size} ${size}`}
      preserveAspectRatio="none"
      className="pointer-events-none absolute inset-0 size-full"
    >
      <path d={d} fill="none" stroke="rgba(0,0,0,0.55)" strokeWidth={2.4} vectorEffect="non-scaling-stroke" />
      <path d={d} fill="none" stroke="rgba(255,255,255,0.9)" strokeWidth={1.1} vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

export function InView({ places, max = 6 }: { places: Places; max?: number }) {
  const shown = places.countries.filter((c) => c.share >= 0.005).slice(0, max);
  if (!shown.length && places.water_share > 0.99) return <span className="text-xs text-muted-foreground">Open ocean</span>;
  return (
    <ul className="flex flex-wrap gap-1.5" aria-label="Countries in view">
      {shown.map((c) => (
        <li key={c.name} className="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs" title={`${(c.share * 100).toFixed(0)}% of the crop`}>
          <span aria-hidden>{flag(c.iso2)}</span>
          {c.name}
          <span className="text-muted-foreground tabular">{(c.share * 100).toFixed(0)}%</span>
        </li>
      ))}
      {places.water_share >= 0.05 ? (
        <li className="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs text-muted-foreground">
          Water <span className="tabular">{(places.water_share * 100).toFixed(0)}%</span>
        </li>
      ) : null}
    </ul>
  );
}
