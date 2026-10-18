"use client";

import { useState } from "react";

import { ChartTooltip } from "@/components/chart-tooltip";

export type GapBar = { gap: number; model: number | null; blend: number | null };

const W = 300;
const H = 180;
const M = { top: 20, right: 8, bottom: 30, left: 40 };

/** Small multiples share one y-scale (`max`) so bar heights compare across sensors. */
export function GapBarChart({
  label,
  bars,
  max,
}: {
  label: string;
  bars: GapBar[];
  max: number;
}) {
  const [active, setActive] = useState<number | null>(null);
  const iw = W - M.left - M.right;
  const ih = H - M.top - M.bottom;
  const band = iw / Math.max(1, bars.length);
  const bw = Math.min(28, (band - 12) / 2);
  const y = (v: number) => M.top + ih - (v / (max || 1)) * ih;
  const ticks = niceTicks(max);

  const summary = bars
    .map((b) => `${b.gap} min: model ${fmt(b.model)}, blend ${fmt(b.blend)}`)
    .join("; ");

  return (
    <figure className="min-w-0">
      <figcaption className="text-xs text-ink">{label}</figcaption>
      <div className="relative mt-1" onPointerLeave={() => setActive(null)}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${label} L1 error in kelvin by gap. ${summary}`} className="h-auto w-full">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={M.left} x2={W - M.right} y1={y(t)} y2={y(t)} className="stroke-rule" strokeWidth={1} />
            <text x={M.left - 4} y={y(t)} dy="0.32em" textAnchor="end" className="fill-ink-muted text-[12px] tabular">
              {t}
            </text>
          </g>
        ))}
        {bars.map((b, i) => {
          const cx = M.left + band * i + band / 2;
          return (
            <g key={b.gap} onPointerEnter={() => setActive(i)} onPointerMove={() => setActive(i)}>
              <rect x={cx - band / 2} y={M.top} width={band} height={ih} className={active === i ? "fill-muted" : "fill-transparent"} />
              <Bar x={cx - bw - 1} w={bw} v={b.model} y={y} base={M.top + ih} cls="fill-chart-1" label={`Model, ${b.gap} min gap: ${fmt(b.model)}`} />
              <Bar x={cx + 1} w={bw} v={b.blend} y={y} base={M.top + ih} cls="fill-chart-4" label={`Linear blend, ${b.gap} min gap: ${fmt(b.blend)}`} />
              <text x={cx} y={H - M.bottom + 14} textAnchor="middle" className="fill-ink-muted text-[12px]">
                {b.gap} min
              </text>
            </g>
          );
        })}
        <line x1={M.left} x2={W - M.right} y1={M.top + ih} y2={M.top + ih} className="stroke-ink-muted" strokeWidth={1} />
      </svg>
      {active !== null && bars[active] ? (
        <ChartTooltip
          x={M.left + band * active + band / 2}
          y={y(Math.max(bars[active].model ?? 0, bars[active].blend ?? 0))}
          width={W}
          height={H}
          title={`${label}, ${bars[active].gap} min gap`}
          rows={[
            { label: "Model error", value: fmt(bars[active].model), swatch: "bg-chart-1" },
            { label: "Blend error", value: fmt(bars[active].blend), swatch: "bg-chart-4" },
            {
              label: "Reduction",
              value:
                bars[active].model != null && bars[active].blend != null
                  ? `${(bars[active].blend! - bars[active].model!).toFixed(2)} K`
                  : "n/a",
            },
          ]}
        />
      ) : null}
      </div>
    </figure>
  );
}

function Bar({
  x,
  w,
  v,
  y,
  base,
  cls,
  label,
}: {
  x: number;
  w: number;
  v: number | null;
  y: (v: number) => number;
  base: number;
  cls: string;
  label: string;
}) {
  if (v === null) {
    return (
      <text x={x + w / 2} y={base - 4} textAnchor="middle" className="fill-ink-muted text-[12px]">
        n/a
        <title>{label}</title>
      </text>
    );
  }
  const top = y(v);
  return (
    <g>
      <rect x={x} y={top} width={w} height={Math.max(0.5, base - top)} className={cls}>
        <title>{label}</title>
      </rect>
      <text x={x + w / 2} y={top - 3} textAnchor="middle" className="fill-ink text-[12px] tabular">
        {v.toFixed(1)}
      </text>
    </g>
  );
}

function fmt(v: number | null) {
  return v === null ? "n/a" : `${v.toFixed(2)} K`;
}

function niceTicks(max: number): number[] {
  if (!(max > 0)) return [0];
  const raw = max / 4;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const out: number[] = [];
  for (let t = 0; t <= max + 1e-9; t += step) out.push(Number(t.toFixed(6)));
  return out;
}
