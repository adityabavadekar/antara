"use client";

import { ChevronLeft, ChevronRight, Columns2, Flame, Film, Pause, Play, SplitSquareHorizontal } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { LabeledSelect } from "@/components/layout/labeled-select";
import { ColormapLegend } from "@/components/thermal/colormap-legend";
import {
  COLORMAPS,
  classifyTemperature,
  decodeBtArray,
  kelvinAt,
  kelvinToCelsius,
  quantumK,
  type BtCodes,
  type ColormapName,
} from "@/components/thermal/colormap";
import { FrameKind } from "@/components/thermal/frame-kind";
import { ProbeSurface, TirCanvas, layerSize, type ProbePoint, type TirLayer } from "@/components/thermal/tir-canvas";
import { Button } from "@/components/ui/button";
import { Slider } from "@/components/ui/slider";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { InterpolateIndexedResponse } from "@/lib/api";
import { fmtTime, sensorLabel } from "@/lib/format";
import { cn } from "@/lib/utils";

export type ViewMode = "side" | "swipe" | "diff" | "motion";

type Frame = {
  key: "t0" | "pred" | "truth" | "t2";
  label: string;
  time: string;
  kind: "native" | "interpolated";
  layer: TirLayer | null;
  codes: BtCodes | null;
  alt: string;
};

const FPS = [1, 2, 4];

/** Four ways to compare a synthesized midpoint with its inputs and the observed truth:
 *  side by side, a swipe between T̂1 and T1, the |T̂1 − T1| error map, and a motion loop
 *  T0 → T̂1 → T2. With 8-bit arrays in the response, frames render client side through a
 *  selectable colormap and a shared pixel probe reads kelvin in every frame; without them
 *  the server PNGs are shown and the probe reports position only. */
export function CompareViewport({
  result,
  busy,
  onPick,
}: {
  result: InterpolateIndexedResponse;
  busy: boolean;
  onPick: (fx: number, fy: number) => void;
}) {
  const [mode, setMode] = useState<ViewMode>("side");
  const [colormap, setColormap] = useState<ColormapName>("thermal");
  const [probe, setProbe] = useState<ProbePoint | null>(null);
  const [swipe, setSwipe] = useState(50);

  const frames = useMemo(() => buildFrames(result), [result]);
  const byKey = Object.fromEntries(frames.map((f) => [f.key, f])) as Record<Frame["key"], Frame>;
  const pred = byKey.pred;
  const truth = byKey.truth;
  const hasArrays = frames.every((f) => f.key === "truth" || f.codes);
  const hasTruth = Boolean(truth.layer);

  const errorLayer: TirLayer | null =
    pred.codes && truth.codes
      ? { kind: "diff", a: pred.codes, b: truth.codes }
      : result.images.abs_error
        ? { kind: "png", image: result.images.abs_error }
        : null;

  const grid = layerSize(pred.layer!);
  const where = `${sensorLabel(result.sensor)}, ${result.crop.size} px crop`;
  const surface = {
    width: grid.width,
    height: grid.height,
    probe,
    onProbe: setProbe,
    onPick: busy ? undefined : onPick,
  };
  const cmap = hasArrays ? colormap : "thermal";
  const effectiveMode = !hasTruth && (mode === "swipe" || mode === "diff") ? "side" : mode;

  return (
    <div className={cn(busy && "opacity-60 motion-safe:transition-opacity")}>
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-rule p-4">
        <Tabs value={effectiveMode} onValueChange={(v) => setMode(v as ViewMode)}>
          <TabsList aria-label="Comparison mode" className="h-auto flex-wrap rounded-none">
            <TabsTrigger value="side" className="rounded-none">
              <Columns2 aria-hidden /> Side by side
            </TabsTrigger>
            <TabsTrigger value="swipe" disabled={!hasTruth} className="rounded-none" title={hasTruth ? undefined : "Needs the observed midpoint T1"}>
              <SplitSquareHorizontal aria-hidden /> Swipe
            </TabsTrigger>
            <TabsTrigger value="diff" disabled={!hasTruth} className="rounded-none" title={hasTruth ? undefined : "Needs the observed midpoint T1"}>
              <Flame aria-hidden /> Error map
            </TabsTrigger>
            <TabsTrigger value="motion" className="rounded-none">
              <Film aria-hidden /> Motion
            </TabsTrigger>
          </TabsList>
        </Tabs>
        <LabeledSelect
          id="cv-colormap"
          label="Colormap"
          value={cmap}
          onValueChange={(v) => setColormap(v as ColormapName)}
          options={COLORMAPS}
          disabled={!hasArrays}
          className="w-52"
        />
      </div>
      {!hasTruth ? (
        <p className="border-b border-rule px-4 py-2 text-xs text-ink-muted">
          Swipe and error map need the observed midpoint T1, which is not on disk for this pair.
        </p>
      ) : null}
      {!hasArrays ? (
        <p className="border-b border-rule px-4 py-2 text-xs text-ink-muted">
          The response carried no pixel arrays, so frames are the server-rendered images: the
          colormap is fixed and the probe reports position only.
        </p>
      ) : null}

      <div className="p-4">
        {effectiveMode === "side" ? (
          <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
            {frames.map((f) => (
              <li key={f.key} className="min-w-0">
                <Tile frame={f} colormap={cmap} surface={surface} />
              </li>
            ))}
            <li className="min-w-0">
              <ErrorTile layer={errorLayer} surface={surface} alt={`Absolute error |T̂1 − T1|, ${where}`} />
            </li>
          </ul>
        ) : null}

        {effectiveMode === "swipe" ? (
          <div className="mx-auto max-w-lg">
            <ProbeSurface {...surface} label="Swipe comparison, model T̂1 left, observed T1 right" className="border border-rule">
              <TirCanvas layer={truth.layer!} colormap={cmap} alt={truth.alt} />
              <div className="absolute inset-0" style={{ clipPath: `inset(0 ${100 - swipe}% 0 0)` }}>
                <TirCanvas layer={pred.layer!} colormap={cmap} alt={pred.alt} />
              </div>
              <div aria-hidden className="pointer-events-none absolute inset-y-0 w-0.5 bg-ink" style={{ left: `${swipe}%` }} />
              <FrameKind kind="interpolated" className="pointer-events-none absolute top-2 left-2" />
              <FrameKind kind="native" className="pointer-events-none absolute top-2 right-2" />
            </ProbeSurface>
            <div className="mt-3 flex items-center gap-3 text-xs text-ink-muted">
              <span className="shrink-0">T̂1 model</span>
              <Slider
                aria-label="Swipe position: share of the frame showing the model"
                min={0}
                max={100}
                step={1}
                value={[swipe]}
                onValueChange={([v]) => setSwipe(v)}
              />
              <span className="shrink-0">T1 observed</span>
            </div>
          </div>
        ) : null}

        {effectiveMode === "diff" ? (
          <ul className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <li className="min-w-0">
              <Tile frame={pred} colormap={cmap} surface={surface} />
            </li>
            <li className="min-w-0">
              <Tile frame={truth} colormap={cmap} surface={surface} />
            </li>
            <li className="min-w-0">
              <ErrorTile layer={errorLayer} surface={surface} alt={`Absolute error |T̂1 − T1|, ${where}`} />
            </li>
          </ul>
        ) : null}

        {effectiveMode === "motion" ? (
          <MotionLoop frames={frames} colormap={cmap} surface={surface} />
        ) : null}
      </div>

      <ProbeReadout probe={probe} frames={frames} result={result} hasArrays={hasArrays} />

      <div className="grid gap-4 border-t border-rule p-4 sm:grid-cols-2">
        <ColormapLegend kind="bt" colormap={cmap} vmin={result.images.t0.vmin_k} vmax={result.images.t0.vmax_k} />
        <ColormapLegend kind="error" vmin={result.images.abs_error?.vmin_k} vmax={result.images.abs_error?.vmax_k} />
      </div>
    </div>
  );
}

type SurfaceProps = {
  width: number;
  height: number;
  probe: ProbePoint | null;
  onProbe: (p: ProbePoint | null) => void;
  onPick?: (fx: number, fy: number) => void;
};

function Tile({ frame, colormap, surface }: { frame: Frame; colormap: ColormapName; surface: SurfaceProps }) {
  return (
    <figure>
      {frame.layer ? (
        <ProbeSurface {...surface} label={`${frame.label} at ${fmtTime(frame.time)}`} className="border border-rule">
          <TirCanvas layer={frame.layer} colormap={colormap} alt={frame.alt} />
        </ProbeSurface>
      ) : (
        <div className="flex aspect-square w-full items-center justify-center border border-dashed border-rule bg-page p-2 text-center text-xs text-ink-muted">
          No observed midpoint on disk
        </div>
      )}
      <figcaption className="mt-1.5 text-xs">
        <span className={frame.key === "pred" ? "font-semibold text-primary" : "text-ink"}>{frame.label}</span>
        <span className="block font-mono text-ink-muted">{fmtTime(frame.time)}</span>
      </figcaption>
    </figure>
  );
}

function ErrorTile({ layer, surface, alt }: { layer: TirLayer | null; surface: SurfaceProps; alt: string }) {
  return (
    <figure>
      {layer ? (
        <ProbeSurface {...surface} label="Absolute error map" className="border border-rule">
          <TirCanvas layer={layer} alt={alt} />
        </ProbeSurface>
      ) : (
        <div className="flex aspect-square w-full items-center justify-center border border-dashed border-rule bg-page p-2 text-center text-xs text-ink-muted">
          Needs the observed midpoint
        </div>
      )}
      <figcaption className="mt-1.5 text-xs">
        <span className="text-ink">|T̂1 − T1| error</span>
        <span className="block font-mono text-ink-muted">0 to 15 K</span>
      </figcaption>
    </figure>
  );
}

function MotionLoop({ frames, colormap, surface }: { frames: Frame[]; colormap: ColormapName; surface: SurfaceProps }) {
  const [withTruth, setWithTruth] = useState(false);
  const [playing, setPlaying] = useState(
    () => typeof window === "undefined" || !window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  );
  const [fps, setFps] = useState(2);
  const [at, setAt] = useState<Frame["key"]>("t0");

  const loop = useMemo(
    () => frames.filter((f) => f.layer && (f.key !== "truth" || withTruth)),
    [frames, withTruth],
  );
  const idx = Math.max(0, loop.findIndex((f) => f.key === at));
  const frame = loop[idx];

  useEffect(() => {
    if (!playing) return;
    const id = window.setInterval(() => {
      setAt((k) => {
        const i = loop.findIndex((f) => f.key === k);
        return loop[(i + 1) % loop.length].key;
      });
    }, 1000 / fps);
    return () => window.clearInterval(id);
  }, [playing, fps, loop]);

  const go = (d: number) => {
    setPlaying(false);
    setAt(loop[(idx + d + loop.length) % loop.length].key);
  };

  return (
    <div className="mx-auto grid max-w-3xl gap-4 md:grid-cols-[minmax(0,1fr)_14rem]">
      <figure className="min-w-0">
        <ProbeSurface
          {...surface}
          label={`Motion loop, showing ${frame.label}`}
          className={cn("border-2", frame.kind === "native" ? "border-primary" : "border-dashed border-chart-2")}
        >
          <TirCanvas layer={frame.layer!} colormap={colormap} alt={frame.alt} />
          <FrameKind kind={frame.kind} className="pointer-events-none absolute top-2 left-2" />
        </ProbeSurface>
        <figcaption className="mt-2">
          <span className="block text-sm text-ink">{frame.label}</span>
          <span className="font-mono text-xs text-ink-muted">{fmtTime(frame.time)}</span>
        </figcaption>
      </figure>
      <div className="space-y-4">
        <div className="flex items-center gap-2">
          <Button type="button" variant="outline" size="icon" aria-label="Previous frame" onClick={() => go(-1)}>
            <ChevronLeft aria-hidden />
          </Button>
          <Button type="button" size="icon" aria-label={playing ? "Pause" : "Play"} aria-pressed={playing} onClick={() => setPlaying((p) => !p)}>
            {playing ? <Pause aria-hidden /> : <Play aria-hidden />}
          </Button>
          <Button type="button" variant="outline" size="icon" aria-label="Next frame" onClick={() => go(1)}>
            <ChevronRight aria-hidden />
          </Button>
        </div>
        <LabeledSelect
          id="cv-fps"
          label="Speed"
          value={String(fps)}
          onValueChange={(v) => setFps(Number(v))}
          options={FPS.map((f) => ({ value: String(f), label: `${f} frame${f > 1 ? "s" : ""} / s` }))}
        />
        <div role="group" aria-label="Jump to frame" className="flex flex-wrap gap-1">
          {loop.map((f) => (
            <Button
              key={f.key}
              type="button"
              size="sm"
              variant={f.key === frame.key ? "default" : "outline"}
              aria-pressed={f.key === frame.key}
              onClick={() => {
                setPlaying(false);
                setAt(f.key);
              }}
              className="rounded-none"
            >
              {f.key === "pred" ? "T̂1" : f.key === "truth" ? "T1" : f.key.toUpperCase()}
            </Button>
          ))}
        </div>
        <label className="flex items-start gap-2 text-sm text-ink">
          <input
            type="checkbox"
            checked={withTruth}
            disabled={!frames.find((f) => f.key === "truth")?.layer}
            onChange={(e) => setWithTruth(e.target.checked)}
            className="mt-0.5 size-4 accent-primary"
          />
          <span>
            Include observed T1
            <span className="block text-xs text-ink-muted">Loops T0 → T̂1 → T1 → T2 to see where the model departs</span>
          </span>
        </label>
      </div>
    </div>
  );
}

/** Values at the probed pixel in every frame, as text: the accessible form of the probe. */
function ProbeReadout({
  probe,
  frames,
  result,
  hasArrays,
}: {
  probe: ProbePoint | null;
  frames: Frame[];
  result: InterpolateIndexedResponse;
  hasArrays: boolean;
}) {
  const pred = frames.find((f) => f.key === "pred")!;
  const truth = frames.find((f) => f.key === "truth")!;
  const grid = pred.codes ?? (pred.layer ? layerSize(pred.layer) : null);
  const scale = grid ? result.crop.size / grid.width : 1;

  let body: React.ReactNode;
  if (!probe || !grid) {
    body = (
      <p className="text-ink-muted">
        Hover a frame, or focus one and use the arrow keys, to read the pixel in every frame. Click or
        press Enter to re-centre the crop there.
      </p>
    );
  } else {
    const row = Math.round(result.crop.row + (probe.y + 0.5) * scale);
    const col = Math.round(result.crop.col + (probe.x + 0.5) * scale);
    const kp = pred.codes ? kelvinAt(pred.codes, probe.x, probe.y) : NaN;
    const kt = truth.codes ? kelvinAt(truth.codes, probe.x, probe.y) : NaN;
    body = (
      <>
        <p className="font-mono text-xs text-ink-muted">
          pixel ({probe.x}, {probe.y}) · full-frame row {row}, col {col}
        </p>
        {hasArrays ? (
          <div className="mt-2 overflow-x-auto">
            <table className="w-full text-sm">
              <caption className="sr-only">Brightness temperature at the probed pixel</caption>
              <thead>
                <tr className="border-b border-rule text-left text-xs text-ink-muted">
                  <th scope="col" className="py-1 pr-4 font-medium">Frame</th>
                  <th scope="col" className="py-1 pr-4 text-right font-medium">K</th>
                  <th scope="col" className="py-1 pr-4 text-right font-medium">°C</th>
                  <th scope="col" className="py-1 font-medium">Reading</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-rule">
                {frames
                  .filter((f) => f.codes)
                  .map((f) => {
                    const k = kelvinAt(f.codes!, probe.x, probe.y);
                    return (
                      <tr key={f.key}>
                        <th scope="row" className="py-1 pr-4 text-left font-normal whitespace-nowrap">{f.label}</th>
                        <td className="py-1 pr-4 text-right whitespace-nowrap tabular">{Number.isFinite(k) ? k.toFixed(1) : "NaN"}</td>
                        <td className="py-1 pr-4 text-right whitespace-nowrap tabular">
                          {Number.isFinite(k) ? kelvinToCelsius(k).toFixed(1) : "-"}
                        </td>
                        <td className="py-1 text-xs text-ink-muted">{classifyTemperature(k)}</td>
                      </tr>
                    );
                  })}
                {truth.codes ? (
                  <tr>
                    <th scope="row" className="py-1 pr-4 text-left font-normal whitespace-nowrap">|T̂1 − T1|</th>
                    <td className="py-1 pr-4 text-right tabular">
                      {Number.isFinite(kp) && Number.isFinite(kt) ? Math.abs(kp - kt).toFixed(1) : "-"}
                    </td>
                    <td className="py-1 pr-4" />
                    <td className="py-1 text-xs text-ink-muted">± {quantumK(truth.codes).toFixed(2)} K quantisation</td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="mt-1 text-ink-muted">Values need the pixel arrays, which this response did not include.</p>
        )}
      </>
    );
  }

  return (
    <section
      aria-label="Pixel probe"
      aria-live={probe?.via === "keyboard" ? "polite" : "off"}
      className="border-t border-rule px-4 py-3 text-sm"
    >
      {body}
    </section>
  );
}

function buildFrames(r: InterpolateIndexedResponse): Frame[] {
  const where = `${sensorLabel(r.sensor)}, ${r.crop.size} px crop at row ${r.crop.row}, col ${r.crop.col}`;
  const arr = r.arrays ?? null;
  const decode = (a: Parameters<typeof decodeBtArray>[0] | null | undefined) => (a ? decodeBtArray(a) : null);
  const make = (
    key: Frame["key"],
    label: string,
    time: string,
    kind: Frame["kind"],
    codes: BtCodes | null,
    png: InterpolateIndexedResponse["images"]["t0"] | null,
    alt: string,
  ): Frame => ({
    key,
    label,
    time,
    kind,
    codes,
    layer: codes ? { kind: "codes", data: codes } : png ? { kind: "png", image: png } : null,
    alt,
  });
  return [
    make("t0", "T0 observed", r.t0, "native", decode(arr?.t0), r.images.t0, `Observed frame T0 at ${fmtTime(r.t0)}, ${where}`),
    make("pred", "T̂1 model", r.t1, "interpolated", decode(arr?.t1_pred), r.images.t1_pred, `Model-synthesized midpoint at ${fmtTime(r.t1)}, ${where}`),
    make("truth", "T1 observed", r.t1, "native", decode(arr?.t1_truth), r.images.t1_truth, `Observed midpoint at ${fmtTime(r.t1)}, ${where}`),
    make("t2", "T2 observed", r.t2, "native", decode(arr?.t2), r.images.t2, `Observed frame T2 at ${fmtTime(r.t2)}, ${where}`),
  ];
}
