"use client";

import { useState } from "react";

import { ChartTooltip } from "@/components/chart-tooltip";
import type { Cell } from "@/features/evaluation/analysis";

const W = 300;
const H = 190;
const M = { top: 16, right: 44, bottom: 32, left: 44 };

/** Model solid with squares, blend dashed with circles, so the two read apart without colour. */
export function DegradationChart({
  sensor,
  label,
  cells,
  domain,
}: {
  sensor: string;
  label: string;
  cells: Cell[];
  domain: [number, number];
}) {
  const [active, setActive] = useState<number | null>(null);
  const pts = cells.filter((c) => c.sensor === sensor).sort((a, b) => a.gap - b.gap);
  const gaps = pts.map((p) => p.gap);
  const [y0, y1] = domain;
  const iw = W - M.left - M.right;
  const ih = H - M.top - M.bottom;
  const x = (g: number) => (gaps.length < 2 ? M.left + iw / 2 : M.left + ((g - gaps[0]) / (gaps.at(-1)! - gaps[0])) * iw);
  const y = (v: number) => M.top + ih - ((v - y0) / (y1 - y0 || 1)) * ih;
  const ticks = [y0, (y0 + y1) / 2, y1];

  const path = (key: "model" | "blend") =>
    pts
      .filter((p) => p[key].ssim != null)
      .map((p, i) => `${i ? "L" : "M"}${x(p.gap).toFixed(1)},${y(p[key].ssim!).toFixed(1)}`)
      .join("");
  const lastModel = [...pts].reverse().find((p) => p.model.ssim != null);
  const lastBlend = [...pts].reverse().find((p) => p.blend.ssim != null);

  // Keep the two end labels from colliding when the lines finish close together.
  let ym = lastModel ? y(lastModel.model.ssim!) : 0;
  let yb = lastBlend ? y(lastBlend.blend.ssim!) : 0;
  if (lastModel && lastBlend && Math.abs(ym - yb) < 13) {
    const mid = (ym + yb) / 2;
    const up = ym <= yb;
    ym = mid + (up ? -7 : 7);
    yb = mid + (up ? 7 : -7);
  }

  const summary = pts
    .map((p) => `${p.gap} min: model ${p.model.ssim?.toFixed(3) ?? "n/a"}, blend ${p.blend.ssim?.toFixed(3) ?? "n/a"}`)
    .join("; ");

  return (
    <figure className="min-w-0">
      <figcaption className="text-xs text-ink">{label}</figcaption>
      <div className="relative mt-1" onPointerLeave={() => setActive(null)}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${label} SSIM by gap duration. ${summary}`} className="h-auto w-full">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={M.left} x2={W - M.right} y1={y(t)} y2={y(t)} className="stroke-rule" strokeWidth={1} />
            <text x={M.left - 4} y={y(t)} dy="0.32em" textAnchor="end" className="fill-ink-muted text-[12px] tabular">
              {t.toFixed(2)}
            </text>
          </g>
        ))}
        {gaps.map((g) => (
          <text key={g} x={x(g)} y={H - M.bottom + 16} textAnchor="middle" className="fill-ink-muted text-[12px]">
            {g} min
          </text>
        ))}
        <path d={path("blend")} fill="none" className="stroke-chart-4" strokeWidth={2} strokeDasharray="5 4" />
        <path d={path("model")} fill="none" className="stroke-chart-1" strokeWidth={2} />
        {pts.map((p) => (
          <g key={p.gap}>
            {p.blend.ssim != null ? (
              <circle cx={x(p.gap)} cy={y(p.blend.ssim)} r={4} className="fill-chart-4 stroke-surface" strokeWidth={2}>
                <title>{`Linear blend, ${p.gap} min: ${p.blend.ssim.toFixed(3)}`}</title>
              </circle>
            ) : null}
            {p.model.ssim != null ? (
              <rect x={x(p.gap) - 4} y={y(p.model.ssim) - 4} width={8} height={8} className="fill-chart-1 stroke-surface" strokeWidth={2}>
                <title>{`Model, ${p.gap} min: ${p.model.ssim.toFixed(3)}`}</title>
              </rect>
            ) : null}
          </g>
        ))}
        {lastModel ? (
          <text x={x(lastModel.gap) + 8} y={ym} dy="0.32em" className="fill-ink text-[12px]">
            model
          </text>
        ) : null}
        {lastBlend ? (
          <text x={x(lastBlend.gap) + 8} y={yb} dy="0.32em" className="fill-ink-muted text-[12px]">
            blend
          </text>
        ) : null}
        {active !== null ? (
          <line x1={x(active)} x2={x(active)} y1={M.top} y2={M.top + ih} className="stroke-ink-muted" strokeDasharray="2 3" />
        ) : null}
        {pts.map((p, i) => {
          const half = gaps.length < 2 ? iw / 2 : iw / (gaps.length - 1) / 2;
          return (
            <rect
              key={`hit-${p.gap}`}
              x={Math.max(M.left - 10, x(p.gap) - half)}
              y={M.top}
              width={half * 2}
              height={ih}
              fill="transparent"
              onPointerEnter={() => setActive(p.gap)}
              onPointerMove={() => setActive(p.gap)}
              data-i={i}
            />
          );
        })}
      </svg>
      {(() => {
        const p = pts.find((q) => q.gap === active);
        if (!p) return null;
        const m = p.model.ssim;
        const b = p.blend.ssim;
        return (
          <ChartTooltip
            x={x(p.gap)}
            y={y(Math.max(m ?? 0, b ?? 0))}
            width={W}
            height={H}
            title={`${label}, ${p.gap} min gap`}
            rows={[
              { label: "Model SSIM", value: m != null ? m.toFixed(3) : "n/a", swatch: "bg-chart-1" },
              { label: "Blend SSIM", value: b != null ? b.toFixed(3) : "n/a", swatch: "bg-chart-4" },
              { label: "Gain", value: m != null && b != null ? `${m - b >= 0 ? "+" : ""}${(m - b).toFixed(3)}` : "n/a" },
            ]}
          />
        );
      })()}
      </div>
    </figure>
  );
}
