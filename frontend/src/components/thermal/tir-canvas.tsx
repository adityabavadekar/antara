"use client";

import { useEffect, useRef } from "react";

import {
  paintAbsDiff,
  paintCodes,
  type BtCodes,
  type ColormapName,
} from "@/components/thermal/colormap";
import { ThermalImage } from "@/components/thermal/thermal-image";
import type { ThermalImage as Img } from "@/lib/api";
import { cn } from "@/lib/utils";

/** What a tile shows: BT codes through a client colormap, |a - b| through the error map,
 *  or the server PNG when the response carried no arrays. */
export type TirLayer =
  | { kind: "codes"; data: BtCodes }
  | { kind: "diff"; a: BtCodes; b: BtCodes }
  | { kind: "png"; image: Img };

export function layerSize(layer: TirLayer): { width: number; height: number } {
  if (layer.kind === "codes") return layer.data;
  if (layer.kind === "diff") return layer.a;
  return layer.image;
}

/** One thermal frame. Off-disk pixels are transparent, so the page ground shows through. */
export function TirCanvas({
  layer,
  colormap = "thermal",
  alt,
  className,
}: {
  layer: TirLayer;
  colormap?: ColormapName;
  alt: string;
  className?: string;
}) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx || layer.kind === "png") return;
    const img = layer.kind === "codes" ? paintCodes(layer.data, colormap) : paintAbsDiff(layer.a, layer.b);
    ctx.putImageData(img, 0, 0);
  }, [layer, colormap]);

  if (layer.kind === "png") {
    return <ThermalImage image={layer.image} alt={alt} className={className} />;
  }
  const { width, height } = layerSize(layer);
  return (
    <canvas
      ref={ref}
      width={width}
      height={height}
      role="img"
      aria-label={alt}
      className={cn("block h-auto w-full bg-page [image-rendering:pixelated]", className)}
    />
  );
}

export type ProbePoint = { x: number; y: number; via: "pointer" | "keyboard" };

/** Makes its children a probe target on a width x height pixel grid. Pointer hover or arrow
 *  keys set the probe (Shift steps 10 px), Escape clears it, click or Enter calls `onPick`
 *  with the fractional position, which the workbench uses to re-centre the crop. The crosshair
 *  is drawn from the shared probe so every tile marks the same pixel. */
export function ProbeSurface({
  width,
  height,
  probe,
  onProbe,
  onPick,
  label,
  className,
  children,
}: {
  width: number;
  height: number;
  probe: ProbePoint | null;
  onProbe: (p: ProbePoint | null) => void;
  onPick?: (fx: number, fy: number) => void;
  label: string;
  className?: string;
  children: React.ReactNode;
}) {
  function fromPointer(e: React.PointerEvent<HTMLDivElement> | React.MouseEvent<HTMLDivElement>) {
    const r = e.currentTarget.getBoundingClientRect();
    const fx = (e.clientX - r.left) / r.width;
    const fy = (e.clientY - r.top) / r.height;
    return { fx: Math.min(1, Math.max(0, fx)), fy: Math.min(1, Math.max(0, fy)) };
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLDivElement>) {
    const step = e.shiftKey ? 10 : 1;
    const cur = probe ?? { x: Math.floor(width / 2), y: Math.floor(height / 2), via: "keyboard" as const };
    let { x, y } = cur;
    if (e.key === "ArrowLeft") x -= step;
    else if (e.key === "ArrowRight") x += step;
    else if (e.key === "ArrowUp") y -= step;
    else if (e.key === "ArrowDown") y += step;
    else if (e.key === "Escape") {
      onProbe(null);
      return;
    } else if (e.key === "Enter" && onPick) {
      e.preventDefault();
      onPick((cur.x + 0.5) / width, (cur.y + 0.5) / height);
      return;
    } else return;
    e.preventDefault();
    onProbe({
      x: Math.min(width - 1, Math.max(0, x)),
      y: Math.min(height - 1, Math.max(0, y)),
      via: "keyboard",
    });
  }

  return (
    <div
      role="group"
      tabIndex={0}
      aria-label={`${label}. Arrow keys probe a pixel${onPick ? ", Enter re-centres the crop there" : ""}.`}
      className={cn(
        "relative cursor-crosshair touch-none overflow-hidden outline-none select-none focus-visible:ring-2 focus-visible:ring-ring",
        className,
      )}
      onPointerMove={(e) => {
        const { fx, fy } = fromPointer(e);
        onProbe({
          x: Math.min(width - 1, Math.floor(fx * width)),
          y: Math.min(height - 1, Math.floor(fy * height)),
          via: "pointer",
        });
      }}
      onPointerLeave={() => {
        if (probe?.via === "pointer") onProbe(null);
      }}
      onClick={(e) => {
        if (!onPick) return;
        const { fx, fy } = fromPointer(e);
        onPick(fx, fy);
      }}
      onKeyDown={onKeyDown}
    >
      {children}
      {probe ? (
        <>
          <div
            aria-hidden
            className="pointer-events-none absolute inset-y-0 w-px bg-chart-2"
            style={{ left: `${((probe.x + 0.5) / width) * 100}%` }}
          />
          <div
            aria-hidden
            className="pointer-events-none absolute inset-x-0 h-px bg-chart-2"
            style={{ top: `${((probe.y + 0.5) / height) * 100}%` }}
          />
        </>
      ) : null}
    </div>
  );
}
