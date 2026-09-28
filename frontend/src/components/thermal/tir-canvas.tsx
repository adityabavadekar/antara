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

/** Shared zoom and pan across every tile of a comparison: content point u (0..1) is drawn at
 *  surface fraction `o + u * s`. `s` is at least 1 and the offsets keep the frame covering the
 *  tile, so a zoomed tile never shows empty ground. */
export type ZoomView = { s: number; ox: number; oy: number };

export const ZOOM_IDENTITY: ZoomView = { s: 1, ox: 0, oy: 0 };
export const ZOOM_MIN = 1;
export const ZOOM_MAX = 16;

export function clampView(v: ZoomView): ZoomView {
  const s = Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, v.s));
  const lo = 1 - s;
  return { s, ox: Math.min(0, Math.max(lo, v.ox)), oy: Math.min(0, Math.max(lo, v.oy)) };
}

/** Zoom by `factor` keeping surface point (fx, fy) fixed; defaults to the tile centre. */
export function zoomAt(v: ZoomView, factor: number, fx = 0.5, fy = 0.5): ZoomView {
  const s = Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, v.s * factor));
  const ux = (fx - v.ox) / v.s;
  const uy = (fy - v.oy) / v.s;
  return clampView({ s, ox: fx - ux * s, oy: fy - uy * s });
}

/** The transformed layer: children drawn under the shared zoom. Used directly where a tile
 *  needs its own clip in screen space (the swipe). */
export function ViewLayer({ view, children }: { view: ZoomView; children: React.ReactNode }) {
  return (
    <div
      style={{
        transform: `translate(${view.ox * 100}%, ${view.oy * 100}%) scale(${view.s})`,
        transformOrigin: "0 0",
      }}
    >
      {children}
    </div>
  );
}

/** Makes its children a probe target on a width x height pixel grid, under a shared zoom.
 *  Pointer hover or arrow keys set the probe (Shift steps 10 px), Escape clears it, click or
 *  Enter calls `onPick` with the fractional position in the frame. With `onView`, the wheel
 *  and + / - keys zoom about the pointer, 0 resets, and dragging pans; a drag never picks. */
export function ProbeSurface({
  width,
  height,
  probe,
  onProbe,
  onPick,
  view = ZOOM_IDENTITY,
  onView,
  overlay,
  label,
  className,
  children,
}: {
  width: number;
  height: number;
  probe: ProbePoint | null;
  onProbe: (p: ProbePoint | null) => void;
  onPick?: (fx: number, fy: number) => void;
  view?: ZoomView;
  onView?: (v: ZoomView) => void;
  /** Drawn in screen space above the zoomed content (labels, dividers, clipped layers). */
  overlay?: React.ReactNode;
  label: string;
  className?: string;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; y: number; ox: number; oy: number; moved: boolean } | null>(null);
  const viewRef = useRef(view);
  const onViewRef = useRef(onView);
  useEffect(() => {
    viewRef.current = view;
    onViewRef.current = onView;
  });

  // React's onWheel is passive, so preventing page scroll needs a native listener.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      const set = onViewRef.current;
      if (!set) return;
      e.preventDefault();
      const r = el.getBoundingClientRect();
      const factor = Math.exp(-e.deltaY * (e.deltaMode === 1 ? 0.05 : 0.0015));
      set(zoomAt(viewRef.current, factor, (e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);

  /** Pointer position as a fraction of the frame content, through the zoom. */
  function toContent(clientX: number, clientY: number) {
    const r = ref.current!.getBoundingClientRect();
    const fx = (clientX - r.left) / r.width;
    const fy = (clientY - r.top) / r.height;
    const ux = (fx - view.ox) / view.s;
    const uy = (fy - view.oy) / view.s;
    return { fx: Math.min(1, Math.max(0, ux)), fy: Math.min(1, Math.max(0, uy)) };
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLDivElement>) {
    if (onView && (e.key === "+" || e.key === "=")) {
      e.preventDefault();
      onView(zoomAt(view, 1.5));
      return;
    }
    if (onView && (e.key === "-" || e.key === "_")) {
      e.preventDefault();
      onView(zoomAt(view, 1 / 1.5));
      return;
    }
    if (onView && e.key === "0") {
      e.preventDefault();
      onView(ZOOM_IDENTITY);
      return;
    }
    const step = e.shiftKey ? 10 : 1;
    const cur = probe ?? { x: Math.floor(width / 2), y: Math.floor(height / 2), via: "keyboard" as const };
    let { x, y } = cur;
    if (e.key === "ArrowLeft") x -= step;
    else if (e.key === "ArrowRight") x += step;
    else if (e.key === "ArrowUp") y -= step;
    else if (e.key === "ArrowDown") y += step;
    else if (e.key === "Escape") {
      if (probe) {
        e.preventDefault();
        onProbe(null);
      }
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

  // Crosshair in screen space so it stays one pixel wide at any zoom; hidden when panned off.
  const cx = probe ? view.ox + ((probe.x + 0.5) / width) * view.s : -1;
  const cy = probe ? view.oy + ((probe.y + 0.5) / height) * view.s : -1;
  const zoomed = view.s > 1.001;

  const hints = [
    "Arrow keys probe a pixel",
    onPick ? "Enter re-centres the crop there" : null,
    onView ? "plus and minus zoom, 0 resets" : null,
  ].filter(Boolean);

  return (
    <div
      ref={ref}
      role="group"
      tabIndex={0}
      aria-label={`${label}. ${hints.join(", ")}.`}
      className={cn(
        "relative touch-none overflow-hidden outline-none select-none focus-visible:ring-2 focus-visible:ring-ring",
        zoomed && onView ? "cursor-grab active:cursor-grabbing" : "cursor-crosshair",
        className,
      )}
      onPointerDown={(e) => {
        if (e.button !== 0 || !onView) return;
        drag.current = { x: e.clientX, y: e.clientY, ox: view.ox, oy: view.oy, moved: false };
        e.currentTarget.setPointerCapture(e.pointerId);
      }}
      onPointerMove={(e) => {
        const d = drag.current;
        if (d && onView && zoomed) {
          const r = e.currentTarget.getBoundingClientRect();
          const dx = e.clientX - d.x;
          const dy = e.clientY - d.y;
          if (Math.abs(dx) + Math.abs(dy) > 3) d.moved = true;
          if (d.moved) {
            onView(clampView({ s: view.s, ox: d.ox + dx / r.width, oy: d.oy + dy / r.height }));
            return;
          }
        }
        const { fx, fy } = toContent(e.clientX, e.clientY);
        onProbe({
          x: Math.min(width - 1, Math.floor(fx * width)),
          y: Math.min(height - 1, Math.floor(fy * height)),
          via: "pointer",
        });
      }}
      onPointerUp={(e) => {
        const d = drag.current;
        drag.current = null;
        if (e.currentTarget.hasPointerCapture(e.pointerId)) e.currentTarget.releasePointerCapture(e.pointerId);
        if (!d || d.moved || !onPick) return;
        const { fx, fy } = toContent(e.clientX, e.clientY);
        onPick(fx, fy);
      }}
      onPointerCancel={() => {
        drag.current = null;
      }}
      onClick={(e) => {
        // Pointer-up handles picks when zoom is enabled; this path covers surfaces without it.
        if (onView || !onPick) return;
        const { fx, fy } = toContent(e.clientX, e.clientY);
        onPick(fx, fy);
      }}
      onPointerLeave={() => {
        if (probe?.via === "pointer" && !drag.current) onProbe(null);
      }}
      onKeyDown={onKeyDown}
    >
      <ViewLayer view={view}>{children}</ViewLayer>
      {overlay}
      {probe && cx >= 0 && cx <= 1 ? (
        <div
          aria-hidden
          className="pointer-events-none absolute inset-y-0 w-px bg-chart-2"
          style={{ left: `${cx * 100}%` }}
        />
      ) : null}
      {probe && cy >= 0 && cy <= 1 ? (
        <div
          aria-hidden
          className="pointer-events-none absolute inset-x-0 h-px bg-chart-2"
          style={{ top: `${cy * 100}%` }}
        />
      ) : null}
    </div>
  );
}
