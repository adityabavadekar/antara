"use client";

import { useMemo, useState } from "react";

import { fmtTime } from "@/lib/format";

type Point = { t: number; v: number | null };
type Band = { from: number; to: number };

const W = 600;
const H = 100;

/** One measure over time as a thin line over a faint area, with index gaps shaded.
 *  Hover or arrow keys move a crosshair; the readout above states the exact value. */
export function SeriesChart({
  label,
  points: raw,
  gaps,
  unit,
  digits,
  domain,
}: {
  label: string;
  points: { t: string; v: number | null }[];
  gaps: { after: string; before: string }[];
  unit: string;
  digits: number;
  /** Fixed y-domain; data-driven with padding when omitted. */
  domain?: [number, number];
}) {
  const [active, setActive] = useState<number | null>(null);

  const { points, bands, t0, t1, y0, y1, segments, stats } = useMemo(() => {
    const points: Point[] = raw
      .map((p) => ({ t: Date.parse(p.t), v: p.v }))
      .filter((p) => !Number.isNaN(p.t))
      .sort((a, b) => a.t - b.t);
    const vals = points.map((p) => p.v).filter((v): v is number => v !== null && Number.isFinite(v));
    const t0 = points[0]?.t ?? 0;
    const t1 = points.at(-1)?.t ?? 1;
    let [y0, y1] = domain ?? [Math.min(...vals), Math.max(...vals)];
    if (!domain) {
      const pad = (y1 - y0) * 0.08 || 1;
      y0 -= pad;
      y1 += pad;
    }
    const bands: Band[] = gaps
      .map((g) => ({ from: Date.parse(g.after), to: Date.parse(g.before) }))
      .filter((b) => !Number.isNaN(b.from) && !Number.isNaN(b.to) && b.to > t0 && b.from < t1);

    // Break the line at missing values rather than drawing across them.
    const segments: Point[][] = [];
    let cur: Point[] = [];
    for (const p of points) {
      if (p.v === null || !Number.isFinite(p.v)) {
        if (cur.length) segments.push(cur);
        cur = [];
      } else cur.push(p);
    }
    if (cur.length) segments.push(cur);

    const mean = vals.reduce((a, b) => a + b, 0) / (vals.length || 1);
    return {
      points,
      bands,
      t0,
      t1,
      y0,
      y1,
      segments,
      stats: { min: Math.min(...vals), max: Math.max(...vals), mean, n: vals.length },
    };
  }, [raw, gaps, domain]);

  if (stats.n === 0) {
    return <p className="text-sm text-ink-muted">{label}: no values in the index.</p>;
  }

  const x = (t: number) => ((t - t0) / (t1 - t0 || 1)) * W;
  const y = (v: number) => H - ((v - y0) / (y1 - y0 || 1)) * H;
  const fmt = (v: number | null) => (v === null ? "-" : `${v.toFixed(digits)}${unit}`);

  const line = segments
    .map((seg) => seg.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.v!).toFixed(1)}`).join(""))
    .join("");
  const area = segments
    .filter((seg) => seg.length > 1)
    .map(
      (seg) =>
        `M${x(seg[0].t).toFixed(1)},${H}` +
        seg.map((p) => `L${x(p.t).toFixed(1)},${y(p.v!).toFixed(1)}`).join("") +
        `L${x(seg.at(-1)!.t).toFixed(1)},${H}Z`,
    )
    .join("");

  const cur = active !== null ? points[active] : null;

  function pick(clientX: number, rect: DOMRect) {
    const t = t0 + ((clientX - rect.left) / rect.width) * (t1 - t0);
    let best = 0;
    for (let i = 1; i < points.length; i++) {
      if (Math.abs(points[i].t - t) < Math.abs(points[best].t - t)) best = i;
    }
    setActive(best);
  }

  function onKey(e: React.KeyboardEvent) {
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      e.preventDefault();
      const step = e.key === "ArrowRight" ? 1 : -1;
      setActive((a) => Math.min(points.length - 1, Math.max(0, (a ?? (step > 0 ? -1 : points.length)) + step)));
    } else if (e.key === "Escape") setActive(null);
  }

  return (
    <figure className="min-w-0">
      <figcaption className="flex flex-wrap items-baseline justify-between gap-x-3 text-xs">
        <span className="text-ink">
          {label}
        </span>
        <span className="font-mono text-ink-muted tabular" aria-live="polite">
          {cur ? `${fmtTime(new Date(cur.t).toISOString())} · ${fmt(cur.v)}` : `mean ${fmt(stats.mean)}`}
        </span>
      </figcaption>
      <div className="mt-1 flex gap-2">
        <div aria-hidden className="flex w-10 shrink-0 flex-col justify-between text-right text-[11px] text-ink-muted tabular">
          <span>{y1.toFixed(digits)}</span>
          <span>{y0.toFixed(digits)}</span>
        </div>
        <div
          role="img"
          tabIndex={0}
          aria-label={`${label}. ${stats.n} samples. Minimum ${fmt(stats.min)}, maximum ${fmt(stats.max)}, mean ${fmt(stats.mean)}. ${bands.length} gaps shaded. Use arrow keys to read values.`}
          className="relative h-24 min-w-0 flex-1 cursor-crosshair border-b border-l border-rule outline-none focus-visible:ring-2 focus-visible:ring-ring"
          onPointerMove={(e) => pick(e.clientX, e.currentTarget.getBoundingClientRect())}
          onPointerLeave={() => setActive(null)}
          onKeyDown={onKey}
          onBlur={() => setActive(null)}
        >
          <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="absolute inset-0 size-full overflow-visible">
            {bands.map((b, i) => (
              <rect
                key={i}
                x={x(Math.max(b.from, t0))}
                y={0}
                width={Math.max(1.5, x(Math.min(b.to, t1)) - x(Math.max(b.from, t0)))}
                height={H}
                className="fill-error"
                fillOpacity={0.14}
              />
            ))}
            <path d={area} className="fill-primary" fillOpacity={0.1} />
            <path
              d={line}
              fill="none"
              className="stroke-primary"
              strokeWidth={1.5}
              vectorEffect="non-scaling-stroke"
              strokeLinejoin="round"
            />
          </svg>
          {cur ? (
            <>
              <div
                aria-hidden
                className="pointer-events-none absolute inset-y-0 w-px bg-ink-muted"
                style={{ left: `${(x(cur.t) / W) * 100}%` }}
              />
              {cur.v !== null ? (
                <div
                  aria-hidden
                  className="pointer-events-none absolute size-2 -translate-x-1/2 -translate-y-1/2 border-2 border-surface bg-primary"
                  style={{ left: `${(x(cur.t) / W) * 100}%`, top: `${(y(cur.v) / H) * 100}%` }}
                />
              ) : null}
            </>
          ) : null}
        </div>
      </div>
      <div aria-hidden className="mt-1 ml-12 flex justify-between font-mono text-[11px] text-ink-muted">
        <span>{fmtTime(new Date(t0).toISOString())}</span>
        <span>{fmtTime(new Date(t1).toISOString())}</span>
      </div>
    </figure>
  );
}
