"use client";

import {
  ChevronLeft,
  ChevronRight,
  Columns2,
  Download,
  Focus,
  MapIcon,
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
  decodeBtArray,
  kelvinAt,
  kelvinToCelsius,
  quantumK,
  type BtCodes,
  type ColormapName,
} from "@/components/thermal/colormap";
import { FrameKind } from "@/components/thermal/frame-kind";
import { BordersLayer, countryAt, flag, type Places } from "@/components/thermal/places";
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
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Slider } from "@/components/ui/slider";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useConfig, useSensorLabel } from "@/components/config-provider";
import { classifyTemperature, type SensorLabeler } from "@/lib/config";
import { fmtTime } from "@/lib/format";
import type { ThermalImage } from "@/lib/api";
import type { InterpolateResult } from "@/lib/api-workspace";
import { fmtLatLon, latLon, type LatLon } from "@/lib/geo";
import { cn } from "@/lib/utils";

export type ViewMode = "focus" | "side" | "swipe" | "diff" | "ssim" | "motion";
export const VIEW_MODES: ViewMode[] = ["focus", "side", "swipe", "diff", "ssim", "motion"];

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

/** Without 8-bit arrays the server PNGs show and the probe reports position only. */
export function CompareViewport({
  result,
  busy,
  onPick,
  pickHint,
  mode,
  onModeChange,
  colormap,
  onColormapChange,
  onExportNc,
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
  /** Exact-BT NetCDF of the whole triplet; absent for uploads. */
  onExportNc?: () => void;
}) {
  const [probe, setProbe] = useState<ProbePoint | null>(null);
  const [focusKey, setFocusKey] = useState<FocusKey>("pred");
  const [borders, setBorders] = useState(true);
  const places = result.provenance?.geo?.places ?? null;
  const [swipe, setSwipe] = useState(50);
  const [view, setView] = useState<ZoomView>(ZOOM_IDENTITY);
  const rootRef = useRef<HTMLDivElement>(null);
  const sensorLabel = useSensorLabel();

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

  const frames = useMemo(() => buildFrames(result, sensorLabel), [result, sensorLabel]);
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
    (needsTruth && !hasTruth) || (mode === "ssim" && !ssimLayer) ? "focus" : mode;
  const focusFrames = focusOptions(frames, errorLayer);
  const focused = focusFrames.find((f) => f.key === focusKey) ?? focusFrames.find((f) => f.key === "pred")!;
  const geoAt = (x: number, y: number): LatLon | null => {
    const g = result.provenance?.geo;
    if (!g) return null;
    const scale = result.crop.size / grid.width;
    return latLon(g.projection, result.crop.row + (y + 0.5) * scale, result.crop.col + (x + 0.5) * scale);
  };

  const truthReason = "No observed T1";
  const ssimReason = !hasTruth
    ? truthReason
    : "Needs API v2";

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
        "flex flex-col bg-surface lg:min-h-0 lg:flex-1",
        fullscreen && "h-full",
        busy && "opacity-60 motion-safe:transition-opacity",
      )}
    >
      <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-rule px-3 py-2">
        <Tabs value={effectiveMode} onValueChange={(v) => onModeChange(v as ViewMode)} className="min-w-0">
          <TabsList aria-label="Comparison mode" className="h-auto max-w-full overflow-x-auto">
            <TabsTrigger value="focus">
              <Focus aria-hidden /> Focus
            </TabsTrigger>
            <TabsTrigger value="side">
              <Columns2 aria-hidden /> Grid
            </TabsTrigger>
            <TabsTrigger value="swipe" disabled={!hasTruth} title={hasTruth ? undefined : truthReason}>
              <SplitSquareHorizontal aria-hidden /> Swipe
            </TabsTrigger>
            <TabsTrigger value="diff" disabled={!hasTruth} title={hasTruth ? undefined : truthReason}>
              <Flame aria-hidden /> Error
            </TabsTrigger>
            <TabsTrigger value="ssim" disabled={!ssimLayer} title={ssimLayer ? undefined : ssimReason}>
              <Grid2x2Check aria-hidden /> SSIM
            </TabsTrigger>
            <TabsTrigger value="motion">
              <Film aria-hidden /> Motion
            </TabsTrigger>
          </TabsList>
        </Tabs>
        <div role="toolbar" aria-label="Zoom and view" className="flex basis-full flex-wrap items-center gap-1.5">
        <select
          aria-label="Colormap"
          title={hasArrays ? "Colormap" : "Needs pixel arrays"}
          value={cmap}
          disabled={!hasArrays}
          onChange={(e) => onColormapChange(e.target.value as ColormapName)}
          className="h-8 rounded-md border bg-background px-2 text-xs"
        >
          {COLORMAPS.map((c) => (
            <option key={c.value} value={c.value}>
              {c.label}
            </option>
          ))}
        </select>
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
        <output aria-live="polite" className="w-11 text-center text-xs text-ink tabular" aria-label="Zoom level">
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
          <RotateCcw aria-hidden />
          <span className="sr-only">Reset view</span>
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          aria-pressed={fullscreen}
          disabled={!canFullscreen}
          title={canFullscreen ? (fullscreen ? "Exit fullscreen" : "Fullscreen") : "This browser or frame does not allow fullscreen"}
          onClick={() => void toggleFullscreen()}
        >
          {fullscreen ? <Minimize aria-hidden /> : <Maximize aria-hidden />}
          <span className="sr-only">{fullscreen ? "Exit fullscreen" : "Fullscreen"}</span>
        </Button>
        <Button
          type="button"
          variant={borders && places ? "secondary" : "outline"}
          size="icon-sm"
          aria-pressed={borders}
          disabled={!places}
          title={places ? (borders ? "Hide borders" : "Show borders") : "No coordinates for this input"}
          onClick={() => setBorders((b) => !b)}
        >
          <MapIcon aria-hidden />
          <span className="sr-only">Borders</span>
        </Button>
        <DownloadMenu
          frames={focusFrames}
          current={effectiveMode === "focus" ? focused.key : "pred"}
          result={result}
          onExportNc={onExportNc}
        />
        </div>
      </div>

      {!hasTruth ? (
        <p className="border-b border-rule px-4 py-2 text-xs text-ink-muted">
          No observed T1: swipe and error maps unavailable
        </p>
      ) : !ssimLayer ? (
        <p className="border-b border-rule px-4 py-2 text-xs text-ink-muted">
          SSIM map: needs API v2
        </p>
      ) : null}
      {!hasArrays ? (
        <p className="border-b border-rule px-4 py-2 text-xs text-ink-muted">
          No pixel arrays: fixed colormap, position-only probe
        </p>
      ) : null}

      <div className={cn("p-3 lg:min-h-0 lg:flex-1", effectiveMode === "focus" ? "flex flex-col" : "overflow-y-auto")}>
        {effectiveMode === "focus" ? (
          <FocusView
            frames={focusFrames}
            current={focused}
            onSelect={setFocusKey}
            colormap={cmap}
            surface={surface}
            fullscreen={fullscreen}
            geoAt={geoAt}
            places={borders ? places : null}
            hoverPlaces={places}
            cropSize={result.crop.size}
          />
        ) : null}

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

      {effectiveMode !== "focus" ? (
        <ProbeReadout probe={probe} frames={frames} result={result} hasArrays={hasArrays} geoAt={geoAt} />
      ) : null}

      <div className="grid shrink-0 gap-4 border-t border-rule px-4 py-2 sm:grid-cols-2">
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
                ? "Loop T0, T̂1, T1, T2"
                : "No observed T1"}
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
  geoAt,
}: {
  probe: ProbePoint | null;
  frames: Frame[];
  result: InterpolateResult;
  hasArrays: boolean;
  geoAt: (x: number, y: number) => LatLon | null;
}) {
  const cfg = useConfig();
  const pred = frames.find((f) => f.key === "pred")!;
  const truth = frames.find((f) => f.key === "truth")!;
  const grid = pred.codes ?? (pred.layer ? layerSize(pred.layer) : null);
  const scale = grid ? result.crop.size / grid.width : 1;

  let body: React.ReactNode;
  if (!probe || !grid) {
    body = (
      <p className="text-ink-muted">
        Hover or focus a frame to probe a pixel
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
          {result.provenance?.geo ? ` · ${fmtLatLon(geoAt(probe.x, probe.y), 3)}` : ""}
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
                        <td className="py-1 text-xs text-ink-muted">{classifyTemperature(cfg, k)}</td>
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
          <p className="mt-1 text-ink-muted">No pixel arrays</p>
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

function buildFrames(r: InterpolateResult, sensorLabel: SensorLabeler): Frame[] {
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

type FocusKey = Frame["key"] | "error";
type FocusFrame = { key: FocusKey; short: string; label: string; time: string | null; layer: TirLayer | null; codes: BtCodes | null; alt: string; kind: Frame["kind"]; png: ThermalImage | null };

function focusOptions(frames: Frame[], errorLayer: TirLayer | null): FocusFrame[] {
  const short: Record<Frame["key"], string> = { t0: "T0", pred: "T̂1", truth: "T1", t2: "T2" };
  const order: Frame["key"][] = ["t0", "pred", "truth", "t2"];
  const out: FocusFrame[] = order
    .map((k) => frames.find((f) => f.key === k)!)
    .filter((f) => f.layer)
    .map((f) => ({ key: f.key, short: short[f.key], label: f.label, time: f.time, layer: f.layer, codes: f.codes, alt: f.alt, kind: f.kind, png: f.layer?.kind === "png" ? f.layer.image : null }));
  if (errorLayer) {
    out.push({ key: "error", short: "|T̂1−T1|", label: "Absolute error", time: null, layer: errorLayer, codes: null, alt: "Absolute error of the model against the observed midpoint", kind: "interpolated", png: errorLayer.kind === "png" ? errorLayer.image : null });
  }
  return out;
}

/** One large frame, the main object on screen; 1-5 or the buttons switch frames. */
function FocusView({
  frames,
  current,
  onSelect,
  colormap,
  surface,
  fullscreen,
  geoAt,
  places,
  hoverPlaces,
  cropSize,
}: {
  frames: FocusFrame[];
  current: FocusFrame;
  onSelect: (k: FocusKey) => void;
  colormap: ColormapName;
  surface: SurfaceProps;
  fullscreen: boolean;
  geoAt: (x: number, y: number) => LatLon | null;
  places: Places | null;
  hoverPlaces: Places | null;
  cropSize: number;
}) {
  const cfg = useConfig();
  const p = surface.probe;
  const k = p && current.codes ? kelvinAt(current.codes, p.x, p.y) : NaN;
  const ll = p ? geoAt(p.x, p.y) : null;
  const country = p ? countryAt(hoverPlaces, p.x, p.y, surface.width, surface.height) : null;
  const v = surface.view;
  const left = p ? (v.ox + ((p.x + 0.5) / surface.width) * v.s) * 100 : 0;
  const top = p ? (v.oy + ((p.y + 0.5) / surface.height) * v.s) * 100 : 0;
  return (
    <div
      className="flex flex-col gap-2 lg:min-h-0 lg:flex-1"
      onKeyDown={(e) => {
        const i = Number(e.key) - 1;
        if (i >= 0 && i < frames.length) onSelect(frames[i].key);
      }}
    >
      <figure className="flex flex-col lg:min-h-0 lg:flex-1">
        <div className={cn("lg:min-h-0 lg:flex-1 lg:[container-type:size]", fullscreen && "min-h-0 flex-1 [container-type:size]")}>
        <div className={cn("mx-auto w-full max-w-[min(56vh,100%)] lg:w-[min(100cqw,100cqh)] lg:max-w-none", fullscreen && "w-[min(100cqw,100cqh)] max-w-none")}>
        <ProbeSurface
          {...surface}
          label={`${current.label}${current.time ? ` at ${fmtTime(current.time)}` : ""}`}
          className={cn("border-2", current.key === "pred" ? "border-dashed border-chart-2" : "border-primary/60")}
          overlay={
            <>
              {current.key !== "error" ? (
                <FrameKind kind={current.kind} className="pointer-events-none absolute top-2 left-2" />
              ) : null}
              {p && p.via === "pointer" && left >= 0 && left <= 100 && top >= 0 && top <= 100 ? (
                <div
                  aria-hidden
                  className="pointer-events-none absolute z-10 rounded-md border bg-popover/95 px-2 py-1 text-xs shadow-md"
                  style={{
                    left: `${left}%`,
                    top: `${top}%`,
                    transform: `translate(${left > 60 ? "calc(-100% - 12px)" : "12px"}, ${top > 70 ? "calc(-100% - 12px)" : "12px"})`,
                  }}
                >
                  {Number.isFinite(k) ? (
                    <span className="block font-semibold tabular">
                      {k.toFixed(1)} K · {kelvinToCelsius(k).toFixed(1)} °C
                    </span>
                  ) : null}
                  {Number.isFinite(k) ? <span className="block text-muted-foreground">{classifyTemperature(cfg, k)}</span> : null}
                  <span className="block font-mono">{fmtLatLon(ll, 3)}</span>
                  {hoverPlaces ? (
                    <span className="block">{country ? `${flag(country.iso2)} ${country.name}` : "Water"}</span>
                  ) : null}
                </div>
              ) : null}
            </>
          }
        >
          <div className="relative">
            <TirCanvas layer={current.layer!} colormap={current.key === "error" ? "thermal" : colormap} alt={current.alt} />
            {places ? <BordersLayer places={places} size={cropSize} /> : null}
          </div>
        </ProbeSurface>
        </div>
        </div>
        <figcaption className="mt-1.5 shrink-0 text-center text-sm">
          <span className="font-medium">{current.label}</span>
          {current.time ? <span className="ml-2 font-mono text-xs text-ink-muted">{fmtTime(current.time)}</span> : null}
        </figcaption>
      </figure>
      <div role="group" aria-label="Frame shown" className="flex shrink-0 flex-wrap justify-center gap-1.5">
        {frames.map((f, i) => (
          <Button
            key={f.key}
            type="button"
            size="sm"
            variant={f.key === current.key ? "default" : "outline"}
            aria-pressed={f.key === current.key}
            title={`${f.label} (key ${i + 1})`}
            onClick={() => onSelect(f.key)}
          >
            {f.short}
            <kbd className="ml-1 text-[10px] opacity-60">{i + 1}</kbd>
          </Button>
        ))}
      </div>
    </div>
  );
}

function saveHref(href: string, name: string) {
  const a = document.createElement("a");
  a.href = href;
  a.download = name;
  a.click();
}

function csvOf(codes: BtCodes): string {
  const rows: string[] = [];
  for (let y = 0; y < codes.height; y++) {
    const row: string[] = [];
    for (let x = 0; x < codes.width; x++) {
      const k = kelvinAt(codes, x, y);
      row.push(Number.isFinite(k) ? k.toFixed(2) : "");
    }
    rows.push(row.join(","));
  }
  return rows.join("\n");
}

function DownloadMenu({
  frames,
  current,
  result,
  onExportNc,
}: {
  frames: FocusFrame[];
  current: FocusKey;
  result: InterpolateResult;
  onExportNc?: () => void;
}) {
  const f = frames.find((x) => x.key === current) ?? frames[0];
  const stamp = (f.time ?? result.t1 ?? "frame").replace(/[:]/g, "").replace(/\..*$/, "");
  const base = `antara_${result.sensor ?? "upload"}_${f.short.replace(/[^A-Za-z0-9]/g, "") || "frame"}_${stamp}`;
  const png = f.png ?? (f.key === "t0" ? result.images.t0 : f.key === "t2" ? result.images.t2 : f.key === "truth" ? result.images.t1_truth : f.key === "pred" ? result.images.t1_pred : result.images.abs_error);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button type="button" variant="outline" size="sm">
          <Download aria-hidden /> Download
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="min-w-64">
        <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">{f.label}</DropdownMenuLabel>
        <DropdownMenuItem disabled={!png} onSelect={() => png && saveHref(`data:image/png;base64,${png.png_b64}`, `${base}.png`)}>
          Image (PNG, thermal palette)
        </DropdownMenuItem>
        <DropdownMenuItem
          disabled={!f.codes}
          onSelect={() =>
            f.codes && saveHref(URL.createObjectURL(new Blob([csvOf(f.codes)], { type: "text/csv" })), `${base}_kelvin.csv`)
          }
        >
          Brightness temperature (CSV, K, 8-bit)
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem disabled={!onExportNc} onSelect={() => onExportNc?.()}>
          All frames, exact BT (NetCDF)
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
