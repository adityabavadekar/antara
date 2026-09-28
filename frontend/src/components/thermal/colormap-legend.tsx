"use client";

import { useConfig } from "@/components/config-provider";
import {
  btStops,
  cssGradient,
  errorStops,
  kelvinToCelsius,
  reverse,
  type ColormapName,
} from "@/components/thermal/colormap";

const SSIM_TICKS = [0, 0.25, 0.5, 0.75, 1];

function evenTicks(lo: number, hi: number, n = 4): number[] {
  return Array.from({ length: n }, (_, i) => lo + ((hi - lo) * i) / (n - 1));
}

/** Gradients are allowed here only: they encode data. */
export function ColormapLegend({
  kind,
  colormap = "thermal",
  vmin,
  vmax,
}: {
  kind: "bt" | "error" | "ssim";
  colormap?: ColormapName;
  vmin?: number;
  vmax?: number;
}) {
  const cfg = useConfig();
  const range = kind === "bt" ? cfg.bt_display_k : cfg.error_display_k;
  const lo = kind === "ssim" ? 0 : (vmin ?? range[0]);
  const hi = kind === "ssim" ? 1 : (vmax ?? range[1]);
  const unit = kind === "ssim" ? "" : " K";
  const pos = (k: number) => `${((k - lo) / (hi - lo || 1)) * 100}%`;
  const title =
    kind === "bt" ? "Brightness temperature" : kind === "ssim" ? "Local SSIM, T̂1 against T1" : "Absolute error |T̂1 − T1|";
  const ends =
    kind === "bt"
      ? ["coldest cloud tops", "warm surface"]
      : kind === "ssim"
        ? ["no structural match, bright", "identical structure, dark"]
        : ["exact", `${hi} K or more`];
  const ticks = (kind === "bt" ? cfg.legend_ticks_k : kind === "ssim" ? SSIM_TICKS : evenTicks(lo, hi)).filter(
    (t) => t >= lo && t <= hi,
  );
  const gradient = cssGradient(
    kind === "bt" ? btStops(cfg, colormap) : kind === "ssim" ? reverse(errorStops(cfg)) : errorStops(cfg),
  );

  return (
    <figure className="min-w-0 text-xs text-ink-muted">
      <figcaption className="mb-1 text-ink">{title}</figcaption>
      <div
        role="img"
        aria-label={`${title} colour scale from ${lo}${unit} (${ends[0]}) to ${hi}${unit} (${ends[1]})`}
        className="h-3 w-full border border-rule"
        style={{ background: gradient }}
      />
      <div aria-hidden className="relative mt-1 h-7 tabular">
        {ticks.map((t, i) => (
          <span
            key={t}
            className="absolute top-0 flex flex-col text-xs leading-tight whitespace-nowrap"
            style={{
              left: pos(t),
              transform: i === 0 ? "none" : i === ticks.length - 1 ? "translateX(-100%)" : "translateX(-50%)",
              alignItems: i === 0 ? "flex-start" : i === ticks.length - 1 ? "flex-end" : "center",
            }}
          >
            <span className="text-ink">{kind === "ssim" ? t.toFixed(2) : `${Math.round(t)} K`}</span>
            {kind === "bt" ? (
              <span className={i % 2 ? "hidden sm:inline" : undefined}>
                {Math.round(kelvinToCelsius(t))}°C
              </span>
            ) : null}
          </span>
        ))}
      </div>
      {kind === "bt" ? (
        <div aria-hidden className="relative mt-1 hidden h-4 border-t border-rule sm:block">
          {cfg.legend_zones_k.filter((z) => z.from_k >= lo && z.to_k <= hi).map((z) => (
            <span
              key={z.label}
              className="absolute top-0.5 truncate text-center text-xs"
              style={{ left: pos(z.from_k), width: `calc(${pos(z.to_k)} - ${pos(z.from_k)})` }}
            >
              {z.label}
            </span>
          ))}
        </div>
      ) : null}
    </figure>
  );
}
