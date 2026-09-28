"use client";

import {
  ChevronLeft,
  ChevronRight,
  Columns2,
  Flame,
  Film,
  Grid2x2Check,
  Maximize,
  Minimize,
  Pause,
  Play,
  RotateCcw,
  SplitSquareHorizontal,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";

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
import {
  ProbeSurface,
  TirCanvas,
  ViewLayer,
  ZOOM_IDENTITY,
  ZOOM_MAX,
  layerSize,
  zoomAt,
  type ProbePoint,
  type TirLayer,
  type ZoomView,
} from "@/components/thermal/tir-canvas";
import { Button } from "@/components/ui/button";
import { Slider } from "@/components/ui/slider";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { fmtTime, sensorLabel } from "@/lib/format";
import type { InterpolateResult } from "@/lib/api-workspace";
import { cn } from "@/lib/utils";

export type ViewMode = "side" | "swipe" | "diff" | "ssim" | "motion";
export const VIEW_MODES: ViewMode[] = ["side", "swipe", "diff", "ssim", "motion"];

type Frame = {
  key: "t0" | "pred" | "truth" | "t2";
  label: string;
  time: string | null;
  kind: "native" | "interpolated";
  layer: TirLayer | null;
  codes: BtCodes | null;
  alt: string;
};

const FPS = [1, 2, 4];

function subscribeFullscreen(cb: () => void) {
  document.addEventListener("fullscreenchange", cb);
  return () => document.removeEventListener("fullscreenchange", cb);
}

/** Five ways to compare a synthesized midpoint with its inputs and the observed truth: side by
 *  side, a swipe between T̂1 and T1, the |T̂1 − T1| error map, the local SSIM map, and a motion
 *  loop T0 → T̂1 → T2. Every tile shares one zoom and pan and one pixel probe, so a feature can
 *  be followed across frames. With 8-bit arrays in the response, frames render client side
 *  through a selectable colormap and the probe reads kelvin; without them the server PNGs are
 *  shown and the probe reports position only. Mode and colormap are controlled so the parent
 *  can keep them in the URL. */
export function CompareViewport({
  result,
  busy,
  onPick,
  pickHint,
  mode,
  onModeChange,
  colormap,
  onColormapChange,
}: {
  result: InterpolateResult;
  busy: boolean;
  onPick?: (fx: number, fy: number) => void;
  /** Why picking is unavailable, when `onPick` is absent. */
  pickHint?: string;
  mode: ViewMode;
  onModeChange: (m: ViewMode) => void;
  colormap: ColormapName;
  onColormapChange: (c: ColormapName) => void;
}) {
  const [probe, setProbe] = useState<ProbePoint | null>(null);
  const [swipe, setSwipe] = useState(50);
  const [view, setView] = useState<ZoomView>(ZOOM_IDENTITY);
  const rootRef = useRef<HTMLDivElement>(null);

  const fullscreen = useSyncExternalStore(
    subscribeFullscreen,
    () => document.fullscreenElement !== null && document.fullscreenElement === rootRef.current,
    () => false,
  );
  const canFullscreen = useSyncExternalStore(
    subscribeFullscreen,
    () => Boolean(document.fullscreenEnabled),
    () => true,
  );

  const frames = useMemo(() => buildFrames(result), [result]);
  const byKey = Object.fromEntries(frames.map((f) => [f.key, f])) as Record<Frame["key"], Frame>;
  const pred = byKey.pred;
  const truth = byKey.truth;
  const hasArrays = frames.every((f) => f.key === "truth" || f.codes);
  const hasTruth = Boolean(truth.layer);
  const ssimImage = result.images.ssim_map ?? null;

  const errorLayer: TirLayer | null =
    pred.codes && truth.codes
      ? { kind: "diff", a: pred.codes, b: truth.codes }
      : result.images.abs_error
        ? { kind: "png", image: result.images.abs_error }
        : null;
  const ssimLayer: TirLayer | null = ssimImage ? { kind: "png", image: ssimImage } : null;

  const grid = layerSize(pred.layer!);
  const where = `${result.sensor ? sensorLabel(result.sensor) : "Uploaded frames"}, ${result.crop.size} px crop`;
  const surface: SurfaceProps = {
    width: grid.width,
    height: grid.height,
    probe,
    onProbe: setProbe,
    onPick: busy ? undefined : onPick,
    view,
    onView: setView,
  };
  const cmap = hasArrays ? colormap : "thermal";
  const needsTruth = mode === "swipe" || mode === "diff" || mode === "ssim";
  const effectiveMode: ViewMode =
    (needsTruth && !hasTruth) || (mode === "ssim" && !ssimLayer) ? "side" : mode;

  const truthReason = "Needs the observed midpoint T1, which is not on disk for this pair";
  const ssimReason = !hasTruth
    ? truthReason
    : "Needs API update: this API returns no images.ssim_map";

  async function toggleFullscreen() {
    try {
      if (fullscreen) await document.exitFullscreen();
      else await rootRef.current?.requestFullscreen();
    } catch {
      // Refused by the browser (iframe policy, no user gesture); the button stays as it was.
    }
  }

  const zoomPct = Math.round(view.s * 100);

  return (
    <div
      ref={rootRef}
      className={cn(
        "bg-surface",
        fullscreen && "h-full overflow-auto",
        busy && "opacity-60 motion-safe:transition-opacity",
      )}
    >
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-rule p-3">
        <Tabs value={effectiveMode} onValueChange={(v) => onModeChange(v as ViewMode)}>
          <TabsList aria-label="Comparison mode" className="h-auto flex-wrap rounded-none">
            <TabsTrigger value="side" className="rounded-none">
              <Columns2 aria-hidden /> Side by side
            </TabsTrigger>
            <TabsTrigger value="swipe" disabled={!hasTruth} className="rounded-none" title={hasTruth ? undefined : truthReason}>
              <SplitSquareHorizontal aria-hidden /> Swipe
            </TabsTrigger>
            <TabsTrigger value="diff" disabled={!hasTruth} className="rounded-none" title={hasTruth ? undefined : truthReason}>
              <Flame aria-hidden /> Error map
            </TabsTrigger>
            <TabsTrigger value="ssim" disabled={!ssimLayer} className="rounded-none" title={ssimLayer ? undefined : ssimReason}>
              <Grid2x2Check aria-hidden /> SSIM map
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
          onValueChange={(v) => onColormapChange(v as ColormapName)}
          options={COLORMAPS}
          disabled={!hasArrays}
          className="w-48"
        />
      </div>

      <div
        role="toolbar"
        aria-label="Zoom and view"
        className="flex flex-wrap items-center gap-2 border-b border-rule px-3 py-2"
      >
        <Button
          type="button"
          variant="outline"
          size="icon-sm"
          aria-label="Zoom out"
          disabled={view.s <= 1}
          title={view.s <= 1 ? "Already at the whole crop" : "Zoom out"}
          onClick={() => setView((v) => zoomAt(v, 1 / 1.5))}
        >
          <ZoomOut aria-hidden />
        </Button>
        <output aria-live="polite" className="w-14 text-center text-xs text-ink tabular" aria-label="Zoom level">
          {zoomPct}%
        </output>
        <Button
          type="button"
          variant="outline"
          size="icon-sm"
          aria-label="Zoom in"
          disabled={view.s >= ZOOM_MAX}
          title={view.s >= ZOOM_MAX ? `Maximum zoom is ${ZOOM_MAX * 100}%` : "Zoom in"}
          onClick={() => setView((v) => zoomAt(v, 1.5))}
        >
          <ZoomIn aria-hidden />
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={view.s === 1 && view.ox === 0 && view.oy === 0}
          title="Show the whole crop"
          onClick={() => setView(ZOOM_IDENTITY)}
        >
          <RotateCcw aria-hidden /> Reset view
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          aria-pressed={fullscreen}
          disabled={!canFullscreen}
          title={canFullscreen ? undefined : "This browser or frame does not allow fullscreen"}
          onClick={() => void toggleFullscreen()}
        >
          {fullscreen ? <Minimize aria-hidden /> : <Maximize aria-hidden />}
          {fullscreen ? "Exit fullscreen" : "Fullscreen"}
        </Button>
        <p className="ml-auto text-xs text-ink-muted">
          Wheel or <kbd className="font-mono">+</kbd>/<kbd className="font-mono">−</kbd> to zoom,
          drag to pan, <kbd className="font-mono">0</kbd> resets
          {onPick ? ". Click re-centres the crop" : pickHint ? `. ${pickHint}` : ""}
        </p>
      </div>

      {!hasTruth ? (
        <p className="border-b border-rule px-4 py-2 text-xs text-ink-muted">
          Swipe, error map and SSIM map need the observed midpoint T1, which is not available for these frames.
        </p>
      ) : !ssimLayer ? (
        <p className="border-b border-rule px-4 py-2 text-xs text-ink-muted">
          SSIM map needs API update: the connected API does not return <code className="font-mono">images.ssim_map</code>.
        </p>
      ) : null}
      {!hasArrays ? (
        <p className="border-b border-rule px-4 py-2 text-xs text-ink-muted">
          The response carried no pixel arrays, so frames are the server-rendered images: the
          colormap is fixed and the probe reports position only.
        </p>
      ) : null}

      <div className="p-3">
        {effectiveMode === "side" ? (
          <ul className={cn("grid grid-cols-2 gap-3 sm:grid-cols-3", fullscreen && "xl:grid-cols-5")}>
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
          <div className={cn("mx-auto", fullscreen ? "max-w-[min(90vh,100%)]" : "max-w-xl")}>
            <ProbeSurface
              {...surface}
              label="Swipe comparison, model T̂1 left, observed T1 right"
              className="border border-rule"
              overlay={
                <>
                  <div className="absolute inset-0" style={{ clipPath: `inset(0 ${100 - swipe}% 0 0)` }}>
                    <ViewLayer view={view}>
                      <TirCanvas layer={pred.layer!} colormap={cmap} alt={pred.alt} />
                    </ViewLayer>
                  </div>
                  <div aria-hidden className="pointer-events-none absolute inset-y-0 w-0.5 bg-ink" style={{ left: `${swipe}%` }} />
                  <FrameKind kind="interpolated" className="pointer-events-none absolute top-2 left-2" />
                  <FrameKind kind="native" className="pointer-events-none absolute top-2 right-2" />
                </>
              }
            >
              <TirCanvas layer={truth.layer!} colormap={cmap} alt={truth.alt} />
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

        {effectiveMode === "diff" || effectiveMode === "ssim" ? (
          <ul className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <li className="min-w-0">
              <Tile frame={pred} colormap={cmap} surface={surface} />
            </li>
            <li className="min-w-0">
              <Tile frame={truth} colormap={cmap} surface={surface} />
            </li>
            <li className="min-w-0">
              {effectiveMode === "diff" ? (
                <ErrorTile layer={errorLayer} surface={surface} alt={`Absolute error |T̂1 − T1|, ${where}`} />
              ) : (
                <figure>
                  <ProbeSurface {...surface} label="Local SSIM map" className="border border-rule">
                    <TirCanvas layer={ssimLayer!} alt={`Local SSIM of T̂1 against T1, ${where}; bright is poor structural match`} />
                  </ProbeSurface>
                  <figcaption className="mt-1.5 text-xs">
                    <span className="text-ink">Local SSIM</span>
                    <span className="block font-mono text-ink-muted">bright = low SSIM</span>
                  </figcaption>
                </figure>
              )}
            </li>
          </ul>
        ) : null}

        {effectiveMode === "motion" ? (
          <MotionLoop frames={frames} colormap={cmap} surface={surface} wide={fullscreen} />
        ) : null}
      </div>

      <ProbeReadout probe={probe} frames={frames} result={result} hasArrays={hasArrays} />

      <div className="grid gap-4 border-t border-rule p-4 sm:grid-cols-2">
        <ColormapLegend kind="bt" colormap={cmap} vmin={result.images.t0.vmin_k} vmax={result.images.t0.vmax_k} />
        {effectiveMode === "ssim" ? (
          <ColormapLegend kind="ssim" />
        ) : (
          <ColormapLegend kind="error" vmin={result.images.abs_error?.vmin_k} vmax={result.images.abs_error?.vmax_k} />
        )}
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
  view: ZoomView;
  onView: (v: ZoomView) => void;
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
          No observed midpoint. Pick a pair marked &ldquo;truth&rdquo; or upload T1.
        </div>
      )}
      <figcaption className="mt-1.5 text-xs">
        <span className={frame.key === "pred" ? "font-semibold text-primary" : "text-ink"}>{frame.label}</span>
        <span className="block truncate font-mono text-ink-muted">{fmtTime(frame.time)}</span>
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

function MotionLoop({
  frames,
  colormap,
  surface,
  wide,
}: {
  frames: Frame[];
  colormap: ColormapName;
  surface: SurfaceProps;
  wide: boolean;
}) {
  const [withTruth, setWithTruth] = useState(false);
  // Never starts on its own: autoplay is opt-in, which also honours prefers-reduced-motion.
  const [playing, setPlaying] = useState(false);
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
    <div className={cn("mx-auto grid gap-4 md:grid-cols-[minmax(0,1fr)_13rem]", wide ? "max-w-6xl" : "max-w-3xl")}>
      <figure className="min-w-0">
        <ProbeSurface
          {...surface}
          label={`Motion loop, showing ${frame.label}`}
          className={cn("border-2", frame.kind === "native" ? "border-primary" : "border-dashed border-chart-2")}
          overlay={<FrameKind kind={frame.kind} className="pointer-events-none absolute top-2 left-2" />}
        >
          <TirCanvas layer={frame.layer!} colormap={colormap} alt={frame.alt} />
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
            <span className="block text-xs text-ink-muted">
              {frames.find((f) => f.key === "truth")?.layer
                ? "Loops T0 → T̂1 → T1 → T2 to see where the model departs"
                : "Unavailable: no observed midpoint for these frames"}
            </span>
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
  result: InterpolateResult;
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
        Hover a frame, or focus one and use the arrow keys, to read the pixel in every frame.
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

function buildFrames(r: InterpolateResult): Frame[] {
  const who = r.sensor ? sensorLabel(r.sensor) : "Uploaded frames";
  const where = `${who}, ${r.crop.size} px crop at row ${r.crop.row}, col ${r.crop.col}`;
  const arr = r.arrays ?? null;
  const decode = (a: Parameters<typeof decodeBtArray>[0] | null | undefined) => (a ? decodeBtArray(a) : null);
  const make = (
    key: Frame["key"],
    label: string,
    time: string | null,
    kind: Frame["kind"],
    codes: BtCodes | null,
    png: InterpolateResult["images"]["t0"] | null,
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
