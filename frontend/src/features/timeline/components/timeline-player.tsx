"use client";

import {
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  Download,
  Keyboard,
  MapIcon,
  Maximize,
  Minimize,
  Pause,
  Play,
  RefreshCw,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";

import { LabeledSelect } from "@/components/layout/labeled-select";
import { Panel, Unavailable } from "@/components/layout/panel";
import { Status } from "@/components/layout/status";
import { ColormapLegend } from "@/components/thermal/colormap-legend";
import { FrameKind } from "@/components/thermal/frame-kind";
import { ThermalImage } from "@/components/thermal/thermal-image";
import { BordersLayer, InView, countryAt, flag } from "@/components/thermal/places";
import { decodeBtArray, kelvinAt, kelvinToCelsius } from "@/components/thermal/colormap";
import { ProbeSurface, TirCanvas, ZOOM_IDENTITY, type ProbePoint, type ZoomView } from "@/components/thermal/tir-canvas";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { apiDetail, errorMessage, type SensorFrames, type Timeline, type TimelineFrame } from "@/lib/api";
import { exportTimeline, fmtLocal, isMissingEndpoint, progressText, type Progress } from "@/lib/api-workspace";
import { useConfig, useSensorLabel } from "@/components/config-provider";
import { classifyTemperature, defaultSensor } from "@/lib/config";
import { fmtLatLon, latLon } from "@/lib/geo";
import { fmtClock, fmtNum, fmtTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import { ProgressLine } from "@/features/inference/components/progress-line";
import { WorkspaceColumns } from "@/features/inference/components/workspace-columns";
import { intParam, oneOf } from "@/features/inference/lib/params";
import { useUrlState } from "@/features/inference/lib/url-state";

const COUNTS = [4, 5, 6, 7, 8, 9, 10, 11, 12] as const;
/** Fixed so native-only and densified playback span the same time, isolating smoothness. */
const RATES = [30, 60, 120, 240] as const;
const LATEST = "__latest__";

export type Cadence = "native" | "dense";
type Query = { sensor: string; start: string | null; count: number; size: number; region: string | null };
type Loaded = { key: string; data: Timeline | null; error: string | null };
type FramesList = { sensor: string; times: string[]; error: string | null };

const keyOf = (q: Query) => `${q.sensor}|${q.start ?? ""}|${q.count}|${q.size}|${q.region ?? ""}`;

/** `lat,lon` of a named region the sensor offers; null means the sensor's default centre. */
function regionLatLon(cfg: ReturnType<typeof useConfig>, q: Pick<Query, "sensor" | "region">): string | null {
  const r = cfg.sensors.find((s) => s.id === q.sensor)?.regions?.find((x) => x.id === q.region);
  return r ? `${r.lat},${r.lon}` : null;
}

export function TimelinePlayer({ params }: { params: Record<string, string> }) {
  const sensorLabel = useSensorLabel();
  const cfg = useConfig();
  const { sensors, crop } = cfg;
  const initialSensor = sensors.some((s) => s.id === params.sensor) ? params.sensor : defaultSensor(cfg);
  const initialQuery: Query = {
    sensor: initialSensor,
    start: params.start && !Number.isNaN(Date.parse(params.start)) ? params.start : null,
    count: intParam(params.count, COUNTS) ?? 6,
    size: intParam(params.size, crop.sizes) ?? crop.timeline_default,
    region: params.region ?? null,
  };
  const [draft, setDraft] = useState<Query>(initialQuery);
  const [query, setQuery] = useState<Query>(initialQuery);
  const [nonce, setNonce] = useState(0);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [list, setList] = useState<FramesList | null>(null);
  const [view, setView] = useState({
    i: intParam(params.i) ?? 0,
    cadence: oneOf(params.cad, ["native", "dense"] as const) ?? "dense",
    rate: intParam(params.rate, RATES) ?? 60,
  });
  // Only the first sequence opens at the linked frame; a newly loaded one starts at its first.
  const [initialIndex, setInitialIndex] = useState(view.i);

  const reqKey = `${keyOf(query)}|${nonce}`;
  useEffect(() => {
    let live = true;
    const q = new URLSearchParams({ count: String(query.count), size: String(query.size) });
    if (query.start) q.set("start", query.start);
    const latlon = regionLatLon(cfg, query);
    if (latlon) q.set("latlon", latlon);
    apiDetail<Timeline>(`/v1/timeline/${encodeURIComponent(query.sensor)}?${q}`)
      .then((data) => live && setLoaded({ key: reqKey, data, error: null }))
      .catch((e) => live && setLoaded({ key: reqKey, data: null, error: errorMessage(e) }));
    return () => {
      live = false;
    };
  }, [query, reqKey, cfg]);

  useEffect(() => {
    let live = true;
    apiDetail<SensorFrames>(`/v1/frames/${encodeURIComponent(draft.sensor)}?limit=500`)
      .then(
        (d) =>
          live &&
          setList({ sensor: draft.sensor, times: d.frames.filter((f) => f.local).map((f) => f.t).reverse(), error: null }),
      )
      .catch((e) => live && setList({ sensor: draft.sensor, times: [], error: errorMessage(e) }));
    return () => {
      live = false;
    };
  }, [draft.sensor]);

  const loading = loaded?.key !== reqKey;
  // Keep the previous sequence visible (dimmed) while a new one loads.
  const data = loaded?.data ?? null;
  const listLoading = list?.sensor !== draft.sensor;
  const times = listLoading ? [] : (list?.times ?? []);

  // The link pins the first frame actually shown, so "latest" still reproduces this view.
  const pinnedStart = !loading && data?.frames.length ? data.frames[0].t : query.start;
  useUrlState({
    sensor: query.sensor,
    start: pinnedStart,
    count: query.count,
    size: query.size,
    i: view.i || null,
    cad: view.cadence === "dense" ? null : view.cadence,
    rate: view.rate === 60 ? null : view.rate,
  });

  const startOptions = [
    { value: LATEST, label: `Latest ${draft.count} native frames` },
    ...(draft.start && !times.includes(draft.start) ? [{ value: draft.start, label: `${fmtTime(draft.start)} (from link)` }] : []),
    ...times.slice(0, 300).map((t) => ({ value: t, label: fmtTime(t) })),
  ];

  const controls = (
    <div className="divide-y divide-rule">
      <form
        className="space-y-3 p-3"
        onSubmit={(e) => {
          e.preventDefault();
          setInitialIndex(0);
          setView((v) => ({ ...v, i: 0 }));
          setQuery(draft);
          setNonce((n) => n + 1);
        }}
      >
        <LabeledSelect
          id="tl-sensor"
          label="Sensor"
          value={draft.sensor}
          onValueChange={(v) => setDraft((d) => ({ ...d, sensor: v, start: null, region: null }))}
          options={sensors.map((s) => ({ value: s.id, label: sensorLabel(s.id) }))}
        />
        <LabeledSelect
          id="tl-region"
          label="Region"
          value={draft.region ?? "default"}
          onValueChange={(v) => setDraft((d) => ({ ...d, region: v === "default" ? null : v }))}
          options={(() => {
            const info = sensors.find((x) => x.id === draft.sensor);
            return [
              { value: "default", label: `${info?.default_region?.label ?? "Frame centre"} (default)` },
              ...(info?.regions ?? [])
                .filter((r) => r.label !== info?.default_region?.label)
                .map((r) => ({ value: r.id, label: r.label })),
            ];
          })()}
        />
        <LabeledSelect
          id="tl-start"
          label="Start (first native frame, UTC)"
          value={draft.start ?? LATEST}
          onValueChange={(v) => setDraft((d) => ({ ...d, start: v === LATEST ? null : v }))}
          options={startOptions}
          disabled={listLoading}
          placeholder="Loading frames..."
        />
        <div className="grid grid-cols-2 gap-3">
          <LabeledSelect
            id="tl-count"
            label="Native frames"
            value={String(draft.count)}
            onValueChange={(v) => setDraft((d) => ({ ...d, count: Number(v) }))}
            options={COUNTS.map((c) => ({ value: String(c), label: String(c) }))}
          />
          <LabeledSelect
            id="tl-size"
            label="Crop size"
            value={String(draft.size)}
            onValueChange={(v) => setDraft((d) => ({ ...d, size: Number(v) }))}
            options={crop.sizes.map((s) => ({ value: String(s), label: `${s} px` }))}
          />
        </div>
        <Button type="submit" className="w-full" disabled={loading} aria-describedby="tl-load-status">
          <RefreshCw aria-hidden /> Load sequence
        </Button>
        <div id="tl-load-status" aria-live="polite" className="space-y-2 text-xs text-ink-muted">
          {loading ? (
            <ProgressLine
              label={`Densifying ${query.count} ${sensorLabel(query.sensor)} frames`}
              fraction={null}
            />
          ) : null}
          {!listLoading && list?.error ? (
            <Status tone="bad" className="whitespace-normal">Start list unavailable: {list.error}</Status>
          ) : null}
          {!listLoading && !list?.error && !times.length ? (
            <p>No local frames; latest only</p>
          ) : null}
        </div>
      </form>
      <KeyHints />
    </div>
  );

  const frameCount = data?.frames.length ?? 0;

  return (
    <div className="lg:h-full">
      {data && frameCount ? (
        <Player
          key={loaded?.key}
          data={data}
          query={query}
          controls={controls}
          view={view}
          initialIndex={initialIndex}
          onView={setView}
          loading={loading}
        />
      ) : (
        <WorkspaceColumns
          id="tl"
          left={{ title: "Sequence", content: controls }}
          right={{
            title: "Frame",
            content: (
              <p className="px-3 py-3 text-sm text-ink-muted">No sequence loaded</p>
            ),
          }}
        >
          <div aria-live="polite" aria-busy={loading}>
            {loading ? (
              <div className="space-y-3 rounded-xl border bg-card p-4 shadow-sm">
                <ProgressLine label="Densifying" fraction={null} />
                <Skeleton className="mx-auto aspect-square w-full max-w-lg" />
              </div>
            ) : loaded?.error ? (
              <Panel title="Sequence unavailable" id="tl-error">
                <Unavailable>{loaded.error}</Unavailable>
              </Panel>
            ) : (
              <Panel title="No frames" id="tl-empty">
                <Unavailable>Empty sequence</Unavailable>
              </Panel>
            )}
          </div>
        </WorkspaceColumns>
      )}
    </div>
  );
}

function KeyHints() {
  return (
    <section aria-labelledby="tl-keys" className="p-3 text-xs text-ink-muted">
      <h3 id="tl-keys" className="mb-1.5 flex items-center gap-1.5 font-medium">
        <Keyboard aria-hidden className="size-3.5" /> Keyboard
      </h3>
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1">
        <dt><kbd className="rounded border bg-muted px-1 font-mono">←</kbd> <kbd className="rounded border bg-muted px-1 font-mono">→</kbd></dt>
        <dd>Previous, next frame</dd>
        <dt><kbd className="rounded border bg-muted px-1 font-mono">Space</kbd></dt>
        <dd>Play or pause</dd>
        <dt><kbd className="rounded border bg-muted px-1 font-mono">Home</kbd> <kbd className="rounded border bg-muted px-1 font-mono">End</kbd></dt>
        <dd>First, last frame</dd>
      </dl>
    </section>
  );
}

type View = { i: number; cadence: Cadence; rate: number };

function Player({
  data,
  query,
  controls,
  view,
  initialIndex,
  onView,
  loading,
}: {
  data: Timeline;
  query: Query;
  controls: React.ReactNode;
  view: View;
  initialIndex: number;
  onView: (v: View) => void;
  loading: boolean;
}) {
  const sensorLabel = useSensorLabel();
  const all = data.frames;
  const [currentT, setCurrentT] = useState(() => all[Math.min(all.length - 1, Math.max(0, initialIndex))].t);
  const [playing, setPlaying] = useState(false);
  const nativeOnly = view.cadence === "native";

  const visible = useMemo(() => (nativeOnly ? all.filter((f) => f.kind === "native") : all), [all, nativeOnly]);
  const idx = useMemo(() => nearestIndex(visible, currentT), [visible, currentT]);
  const frame = visible[idx];
  const allIdx = all.findIndex((f) => f.t === frame.t);
  const step = nativeOnly ? data.cadence_min : data.densified_cadence_min;
  const intervalMs = Math.max(80, (step / view.rate) * 1000);

  // Provenance: an interpolated frame was made from its two native neighbours.
  const sources = useMemo(() => {
    if (frame.kind !== "interpolated") return [] as string[];
    return [all[allIdx - 1]?.t, all[allIdx + 1]?.t].filter(Boolean) as string[];
  }, [frame, all, allIdx]);
  // And a native frame fed the interpolated frames on either side.
  const feeds = useMemo(() => {
    if (frame.kind !== "native") return [] as string[];
    return [all[allIdx - 1], all[allIdx + 1]].filter((f) => f?.kind === "interpolated").map((f) => f!.t);
  }, [frame, all, allIdx]);

  // Report the frame to the URL only when at rest, so playback does not churn history state.
  const viewRef = useRef(view);
  useEffect(() => {
    viewRef.current = view;
  });
  useEffect(() => {
    if (!playing && viewRef.current.i !== allIdx) onView({ ...viewRef.current, i: allIdx });
  }, [allIdx, playing, onView]);

  useEffect(() => {
    if (!playing) return;
    const id = window.setInterval(() => {
      setCurrentT((t) => {
        const i = nearestIndex(visible, t);
        return visible[(i + 1) % visible.length].t;
      });
    }, intervalMs);
    return () => window.clearInterval(id);
  }, [playing, visible, intervalMs]);

  const go = (i: number) => setCurrentT(visible[(i + visible.length) % visible.length].t);
  const goRef = useRef({ go, idx, last: visible.length - 1 });
  useEffect(() => {
    goRef.current = { go, idx, last: visible.length - 1 };
  });

  // Page-level shortcuts, so the timeline is operable without first finding a focus target.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
      const t = e.target as HTMLElement | null;
      if (
        t?.closest(
          "input,textarea,select,[contenteditable=true],[role=combobox],[role=listbox],[role=option],[role=slider],[role=tab],[role=radio],[role=menu],[role=menuitem],[role=dialog]",
        )
      )
        return;
      const { go, idx, last } = goRef.current;
      if (e.key === " " || e.key === "k") {
        // Space on an ordinary button activates it; the tick rail forwards Space itself.
        if (e.key === " " && t?.closest("button,a,summary")) return;
        e.preventDefault();
        setPlaying((p) => !p);
      } else if (e.key === "ArrowRight" || e.key === "l") {
        e.preventDefault();
        go(idx + 1);
      } else if (e.key === "ArrowLeft" || e.key === "j") {
        e.preventDefault();
        go(idx - 1);
      } else if (e.key === "Home") {
        e.preventDefault();
        go(0);
      } else if (e.key === "End") {
        e.preventDefault();
        go(last);
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const rootRef = useRef<HTMLDivElement>(null);
  const [borders, setBorders] = useState(true);
  const places = data.geo?.places ?? null;
  const fullscreen = useSyncExternalStore(
    subscribeFullscreen,
    () => document.fullscreenElement !== null && document.fullscreenElement === rootRef.current,
    () => false,
  );
  async function toggleFullscreen() {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await rootRef.current?.requestFullscreen();
    } catch {
      // Refused by the browser; nothing to undo.
    }
  }
  const nNative = all.filter((f) => f.kind === "native").length;
  const nInterp = all.length - nNative;
  const where = `${sensorLabel(data.sensor)}, ${data.crop.size} px crop at row ${data.crop.row}, col ${data.crop.col}`;
  const skipped = data.skipped_pairs ?? [];
  const second = data.densified_cadence_min / 2;

  return (
    <WorkspaceColumns
      id="tl"
      left={{ title: "Sequence", content: controls }}
      right={{
        title: "Frame",
        content: (
          <FrameRail
            data={data}
            frame={frame}
            allIdx={allIdx}
            sources={sources}
            feeds={feeds}
            nNative={nNative}
            nInterp={nInterp}
            skipped={skipped}
            query={query}
          />
        ),
      }}
    >
      <Panel
        title={`${sensorLabel(data.sensor)} · ${nNative} native + ${nInterp} interpolated`}
        id="tl-player"
        className="lg:flex lg:h-full lg:flex-col"
        actions={
          <span className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              variant={borders && places ? "secondary" : "outline"}
              size="icon-sm"
              aria-pressed={borders}
              disabled={!places}
              title={places ? (borders ? "Hide borders" : "Show borders") : "No coordinates"}
              onClick={() => setBorders((b) => !b)}
            >
              <MapIcon aria-hidden />
              <span className="sr-only">Borders</span>
            </Button>
            <FrameDownload frame={frame} sensor={data.sensor} query={query} />
            <Button type="button" variant="outline" size="sm" aria-pressed={fullscreen} onClick={() => void toggleFullscreen()}>
              {fullscreen ? <Minimize aria-hidden /> : <Maximize aria-hidden />}
              {fullscreen ? "Exit" : "Fullscreen"}
            </Button>
          </span>
        }
      >
        <div
          ref={rootRef}
          data-dim
          className={cn("flex flex-col bg-card lg:min-h-0 lg:flex-1", loading && "opacity-60", fullscreen && "h-full")}
        >
          <FrameView data={data} frame={frame} where={where} sources={sources} fullscreen={fullscreen} borders={borders} />

          <div className="shrink-0 border-t border-rule px-4 pt-2 pb-3">
            <div className="mx-auto max-w-3xl">
              <div className="flex items-center gap-3">
                <span className="w-12 shrink-0 text-right font-mono text-xs text-ink-muted tabular">{fmtClock(all[0].t)}</span>
                <Scrubber
                  frames={all}
                  current={frame.t}
                  sources={sources}
                  hiddenKind={nativeOnly ? "interpolated" : null}
                  onSeek={(t) => {
                    setPlaying(false);
                    setCurrentT(t);
                  }}
                />
                <span className="w-12 shrink-0 font-mono text-xs text-ink-muted tabular">{fmtClock(all[all.length - 1].t)}</span>
              </div>

              <div className="mt-2 grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-3">
                <div className="min-w-0">
                  <p className="truncate font-mono text-sm font-medium text-ink tabular" aria-live={playing ? "off" : "polite"}>
                    {fmtTime(frame.t)}
                  </p>
                  <p className="truncate text-xs text-ink-muted">
                    {frame.kind === "native" ? "Observed" : "Generated"} · {allIdx + 1} / {all.length}
                  </p>
                </div>

                <div role="group" aria-label="Transport" className="flex items-center gap-1">
                  <Button type="button" variant="ghost" size="icon" aria-label="First frame" aria-keyshortcuts="Home" title="First frame (Home)" onClick={() => go(0)}>
                    <ChevronsLeft aria-hidden />
                  </Button>
                  <Button type="button" variant="ghost" size="icon" aria-label="Previous frame" aria-keyshortcuts="ArrowLeft" title="Previous frame (←)" onClick={() => go(idx - 1)}>
                    <ChevronLeft aria-hidden />
                  </Button>
                  <Button
                    type="button"
                    className="mx-1 size-11 rounded-full [&_svg]:size-5"
                    aria-label={playing ? "Pause" : "Play"}
                    aria-pressed={playing}
                    aria-keyshortcuts="Space"
                    title={`${playing ? "Pause" : "Play"} (Space)`}
                    onClick={() => setPlaying((p) => !p)}
                  >
                    {playing ? <Pause aria-hidden /> : <Play aria-hidden className="translate-x-px" />}
                  </Button>
                  <Button type="button" variant="ghost" size="icon" aria-label="Next frame" aria-keyshortcuts="ArrowRight" title="Next frame (→)" onClick={() => go(idx + 1)}>
                    <ChevronRight aria-hidden />
                  </Button>
                  <Button type="button" variant="ghost" size="icon" aria-label="Last frame" aria-keyshortcuts="End" title="Last frame (End)" onClick={() => go(visible.length - 1)}>
                    <ChevronsRight aria-hidden />
                  </Button>
                </div>

                <div className="flex min-w-0 items-center justify-end gap-2">
                  <div role="radiogroup" aria-label="Cadence" className="flex rounded-md border p-0.5 text-xs">
                    {(
                      [
                        ["native", data.cadence_min, "Real scans only"],
                        ["dense", data.densified_cadence_min, "With model frames"],
                      ] as const
                    ).map(([key, minutes, hint]) => (
                      <button
                        key={key}
                        type="button"
                        role="radio"
                        aria-checked={view.cadence === key}
                        title={hint}
                        onClick={() => onView({ ...view, i: allIdx, cadence: key })}
                        className={cn(
                          "rounded px-2 py-1 whitespace-nowrap tabular",
                          view.cadence === key ? "bg-primary text-primary-foreground" : "text-ink-muted hover:text-ink",
                        )}
                      >
                        {fmtNum(minutes, minutes % 1 ? 1 : 0)} min
                      </button>
                    ))}
                  </div>
                  <select
                    aria-label="Playback speed"
                    value={String(view.rate)}
                    onChange={(e) => onView({ ...view, i: allIdx, rate: Number(e.target.value) })}
                    className="h-7 rounded-md border bg-background px-1.5 text-xs"
                  >
                    {RATES.map((r) => (
                      <option key={r} value={r}>
                        {r} min/s
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            </div>
          </div>
        </div>
      </Panel>
    </WorkspaceColumns>
  );
}

function CadenceOption({
  checked,
  disabled,
  onSelect,
  label,
  sub,
}: {
  checked: boolean;
  disabled?: boolean;
  onSelect: () => void;
  label: string;
  sub: string;
}) {
  return (
    <label
      title={disabled ? `Unavailable: ${sub}` : undefined}
      className={cn(
        "flex cursor-pointer items-start gap-1.5 border-r border-rule px-2.5 py-1.5 text-sm last:border-r-0 has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring",
        checked && "bg-primary text-primary-foreground",
        disabled && "cursor-not-allowed bg-page text-ink-muted",
      )}
    >
      <input
        type="radio"
        name="tl-cadence"
        checked={checked}
        disabled={disabled}
        onChange={onSelect}
        className="mt-1 size-3.5 accent-primary"
      />
      <span>
        <span className="block tabular">{label}</span>
        <span className={cn("block max-w-[11rem] text-xs", checked ? "text-primary-foreground" : "text-ink-muted")}>
          {disabled ? `${sub}, unavailable` : sub}
        </span>
      </span>
    </label>
  );
}

type ExportState =
  | { kind: "idle" }
  | { kind: "busy"; format: "gif" | "nc"; progress: Progress | null }
  | { kind: "done"; name: string }
  | { kind: "error"; message: string; needsApi: boolean };

function FrameRail({
  data,
  frame,
  allIdx,
  sources,
  feeds,
  nNative,
  nInterp,
  skipped,
  query,
}: {
  data: Timeline;
  frame: TimelineFrame;
  allIdx: number;
  sources: string[];
  feeds: string[];
  nNative: number;
  nInterp: number;
  skipped: { t0: string; t2: string; reason: string }[];
  query: Query;
}) {
  const [exp, setExp] = useState<ExportState>({ kind: "idle" });

  async function doExport(format: "gif" | "nc") {
    setExp({ kind: "busy", format, progress: null });
    try {
      const name = await exportTimeline(
        {
          sensor: data.sensor,
          start: data.frames[0]?.t ?? query.start,
          count: query.count,
          size: query.size,
          latlon: data.geo?.centre ? `${data.geo.centre[0]},${data.geo.centre[1]}` : null,
        },
        format,
        (p) => setExp({ kind: "busy", format, progress: p }),
      );
      setExp({ kind: "done", name });
    } catch (e) {
      setExp({ kind: "error", message: errorMessage(e), needsApi: isMissingEndpoint(e) });
    }
  }

  const blocker =
    exp.kind === "error" && exp.needsApi
      ? "Needs API v2"
      : exp.kind === "busy"
        ? "Export in progress"
        : null;

  return (
    <div className="divide-y divide-rule text-sm">
      <section aria-labelledby="tl-f-now" className="space-y-1.5 p-3">
        <h3 id="tl-f-now" className="text-xs font-medium text-muted-foreground">Current frame</h3>
        <FrameKind kind={frame.kind} />
        <p className="font-mono text-base text-ink tabular">{fmtTime(frame.t)}</p>
        <p className="text-xs text-ink-muted">{fmtLocal(frame.t)}</p>
        <p className="text-xs text-ink-muted">Frame {allIdx + 1} of {data.frames.length}</p>
      </section>

      <section aria-labelledby="tl-f-prov" className="space-y-1.5 p-3">
        <h3 id="tl-f-prov" className="text-xs font-medium text-muted-foreground">Source</h3>
        {frame.kind === "interpolated" ? (
          <>
            <p>
              Generated by {data.model_version ? <span className="font-mono text-xs">{data.model_version}</span> : "the model"} from
            </p>
            <ul className="space-y-1 text-xs">
              {(frame.source?.from ?? sources).map((t, i) => (
                <li key={t}>
                  <span className="font-mono tabular">{fmtClock(t)} UTC</span>
                  {frame.source?.files?.[i] ? (
                    <span className="block font-mono break-all text-ink-muted">{frame.source.files[i]}</span>
                  ) : null}
                </li>
              ))}
            </ul>
            <p className="text-xs text-ink-muted">No real scan exists at this time, so it is not scored.</p>
          </>
        ) : frame.source ? (
          <dl className="space-y-1 text-xs">
            <div>
              <dt className="text-ink-muted">Granule</dt>
              <dd className="font-mono break-all">{frame.source.granule ?? frame.source.file}</dd>
            </div>
            {frame.source.path ? (
              <div>
                <dt className="text-ink-muted">Stored at</dt>
                <dd className="font-mono break-all">data/{frame.source.path}</dd>
              </div>
            ) : null}
            {frame.source.band || frame.source.calibration ? (
              <div>
                <dt className="text-ink-muted">Band, calibration</dt>
                <dd>{[frame.source.band, frame.source.calibration].filter(Boolean).join(" · ")}</dd>
              </div>
            ) : null}
            {frame.source.dataset ? (
              <div>
                <dt className="text-ink-muted">Dataset</dt>
                <dd>
                  <a className="break-all text-primary underline-offset-2 hover:underline" href={frame.source.dataset} target="_blank" rel="noreferrer">
                    {frame.source.dataset.replace(/^https?:\/\/(www\.)?/, "")}
                  </a>
                </dd>
              </div>
            ) : null}
            {feeds.length ? (
              <div>
                <dt className="text-ink-muted">Feeds model frames at</dt>
                <dd className="font-mono tabular">{feeds.map((t) => fmtClock(t)).join(", ")} UTC</dd>
              </div>
            ) : null}
          </dl>
        ) : (
          <p>Observed</p>
        )}
        {data.geo ? (
          <div className="space-y-1.5 pt-1">
            <p className="text-xs text-ink-muted">
              Crop centre <span className="font-mono">{fmtLatLon(data.geo.centre)}</span> (nominal)
            </p>
            {data.geo.places ? <InView places={data.geo.places} /> : null}
          </div>
        ) : null}
      </section>

      <section aria-labelledby="tl-f-seq">
        <h3 id="tl-f-seq" className="px-3 pt-3 pb-1 text-xs font-medium text-muted-foreground">Sequence</h3>
        <dl className="divide-y divide-rule">
          <Fact k="Frames">{nNative} native + {nInterp} interpolated</Fact>
          <Fact k="Crop">
            {data.crop.size} px at ({data.crop.row}, {data.crop.col})
          </Fact>
          <Fact k="Request total">{fmtNum(data.latency_ms, 0)} ms</Fact>
          {data.model_ms != null ? <Fact k="Model time">{fmtNum(data.model_ms, 0)} ms</Fact> : null}
          {data.model_version ? (
            <Fact k="Served model">
              <span className="font-mono text-xs">{data.model_version}</span>
            </Fact>
          ) : null}
        </dl>
      </section>

      <section aria-labelledby="tl-f-skip" className="p-3">
        <h3 id="tl-f-skip" className="mb-1.5 text-xs font-medium text-muted-foreground">Skipped pairs ({skipped.length})</h3>
        {skipped.length ? (
          <ul className="space-y-1.5">
            {skipped.map((s) => (
              <li key={s.t0} className="text-xs">
                <span className="font-mono text-ink tabular">
                  {fmtClock(s.t0)} → {fmtClock(s.t2)}
                </span>
                <span className="block text-ink-muted">{s.reason}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-ink-muted">None</p>
        )}
      </section>

      <section aria-labelledby="tl-f-export" className="space-y-2 p-3">
        <h3 id="tl-f-export" className="text-xs font-medium text-muted-foreground">Export sequence</h3>
        <div className="grid grid-cols-2 gap-2">
          <Button type="button" variant="outline" disabled={blocker !== null} aria-describedby="tl-export-status" onClick={() => void doExport("gif")}>
            <Download aria-hidden /> GIF
          </Button>
          <Button type="button" variant="outline" disabled={blocker !== null} aria-describedby="tl-export-status" onClick={() => void doExport("nc")}>
            <Download aria-hidden /> .nc
          </Button>
        </div>
        <div id="tl-export-status" aria-live="polite" className="text-xs text-ink-muted">
          {exp.kind === "busy" ? (
            <ProgressLine
              label={
                exp.progress
                  ? progressText(exp.progress, `Downloading ${exp.format.toUpperCase()}`)
                  : `Rendering ${exp.format === "gif" ? "GIF" : "NetCDF"}`
              }
              fraction={exp.progress?.total ? exp.progress.loaded / exp.progress.total : null}
            />
          ) : blocker ? (
            <p>{blocker}</p>
          ) : exp.kind === "done" ? (
            <Status tone="good">Saved {exp.name}</Status>
          ) : exp.kind === "error" ? (
            <Status tone="bad" className="whitespace-normal">{exp.message}</Status>
          ) : null}
        </div>
      </section>

      <section className="p-3">
        <ColormapLegend kind="bt" vmin={frame.image.vmin_k} vmax={frame.image.vmax_k} />
      </section>
    </div>
  );
}

function Fact({ k, children }: { k: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3 px-3 py-2">
      <dt className="shrink-0 text-ink-muted">{k}</dt>
      <dd className="min-w-0 text-right break-words text-ink tabular">{children}</dd>
    </div>
  );
}

function nearestIndex(frames: TimelineFrame[], t: string): number {
  const exact = frames.findIndex((f) => f.t === t);
  if (exact >= 0) return exact;
  const target = Date.parse(t);
  let best = 0;
  frames.forEach((f, i) => {
    if (Math.abs(Date.parse(f.t) - target) < Math.abs(Date.parse(frames[best].t) - target)) best = i;
  });
  return best;
}

function subscribeFullscreen(cb: () => void) {
  document.addEventListener("fullscreenchange", cb);
  return () => document.removeEventListener("fullscreenchange", cb);
}

/** The current frame, large and centred; hover reads brightness temperature and coordinates. */
function FrameView({
  data,
  frame,
  where,
  sources,
  fullscreen,
  borders,
}: {
  data: Timeline;
  frame: TimelineFrame;
  where: string;
  sources: string[];
  fullscreen: boolean;
  borders: boolean;
}) {
  const cfg = useConfig();
  const [probe, setProbe] = useState<ProbePoint | null>(null);
  const [view, setView] = useState<ZoomView>(ZOOM_IDENTITY);
  const codes = useMemo(() => (frame.array ? decodeBtArray(frame.array) : null), [frame.array]);
  const w = codes?.width ?? frame.image.width;
  const h = codes?.height ?? frame.image.height;
  const k = probe && codes ? kelvinAt(codes, probe.x, probe.y) : NaN;
  const scale = data.crop.size / w;
  const ll =
    probe && data.geo
      ? latLon(data.geo.projection, data.crop.row + (probe.y + 0.5) * scale, data.crop.col + (probe.x + 0.5) * scale)
      : null;
  const places = data.geo?.places ?? null;
  const country = probe ? countryAt(places, probe.x, probe.y, w, h) : null;
  const left = probe ? (view.ox + ((probe.x + 0.5) / w) * view.s) * 100 : 0;
  const top = probe ? (view.oy + ((probe.y + 0.5) / h) * view.s) * 100 : 0;
  const alt = `${frame.kind === "native" ? "Observed" : "Interpolated"} frame at ${fmtTime(frame.t)}, ${where}`;
  return (
    <figure className="flex flex-col px-4 pt-3 pb-1 lg:min-h-0 lg:flex-1">
      <div className={cn("lg:min-h-0 lg:flex-1 lg:[container-type:size]", fullscreen && "min-h-0 flex-1 [container-type:size]")}>
      <div
        className={cn(
          "mx-auto w-full max-w-[min(66vh,100%)] lg:max-w-none lg:w-[min(100cqw,100cqh)]",
          fullscreen && "max-w-none w-[min(100cqw,100cqh)]",
        )}
      >
        <ProbeSurface
          width={w}
          height={h}
          probe={probe}
          onProbe={setProbe}
          view={view}
          onView={setView}
          label={alt}
          className={cn("border-2", frame.kind === "native" ? "border-primary" : "border-dashed border-chart-2")}
          overlay={
            <>
              <FrameKind kind={frame.kind} className="pointer-events-none absolute top-2 left-2" />
              {probe && probe.via === "pointer" && left >= 0 && left <= 100 && top >= 0 && top <= 100 ? (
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
                    <>
                      <span className="block font-semibold tabular">
                        {k.toFixed(1)} K · {kelvinToCelsius(k).toFixed(1)} °C
                      </span>
                      <span className="block text-muted-foreground">{classifyTemperature(cfg, k)}</span>
                    </>
                  ) : null}
                  <span className="block font-mono">{data.geo ? fmtLatLon(ll, 3) : `px ${probe.x}, ${probe.y}`}</span>
                  {places ? <span className="block">{country ? `${flag(country.iso2)} ${country.name}` : "Water"}</span> : null}
                </div>
              ) : null}
            </>
          }
        >
          <div className="relative">
            {codes ? <TirCanvas layer={{ kind: "codes", data: codes }} alt={alt} /> : <ThermalImage image={frame.image} alt={alt} />}
            {borders && places ? <BordersLayer places={places} size={data.crop.size} /> : null}
          </div>
        </ProbeSurface>
      </div>
      </div>
      <figcaption className="mx-auto mt-1.5 shrink-0 truncate text-center text-xs text-ink-muted">
        {frame.kind === "interpolated" && sources.length === 2
          ? `Generated from the scans at ${sources.map(fmtClock).join(" and ")} UTC`
          : frame.kind === "native"
            ? `Observed scan${frame.source?.granule ? `: ${frame.source.granule}` : ""}`
            : "Generated"}
        {codes ? (data.geo ? " · hover for temperature and coordinates" : " · hover for temperature") : ""}
      </figcaption>
    </figure>
  );
}

function save(href: string, name: string) {
  const a = document.createElement("a");
  a.href = href;
  a.download = name;
  a.click();
}

function FrameDownload({ frame, sensor, query }: { frame: TimelineFrame; sensor: string; query: Query }) {
  const cfg = useConfig();
  const codes = frame.array ? decodeBtArray(frame.array) : null;
  const base = `antara_${sensor}_${frame.kind}_${frame.t.replace(/[:]/g, "").replace(/\..*$/, "")}`;
  function csv() {
    if (!codes) return;
    const rows: string[] = [];
    for (let y = 0; y < codes.height; y++) {
      const r: string[] = [];
      for (let x = 0; x < codes.width; x++) {
        const v = kelvinAt(codes, x, y);
        r.push(Number.isFinite(v) ? v.toFixed(2) : "");
      }
      rows.push(r.join(","));
    }
    save(URL.createObjectURL(new Blob([rows.join("\n")], { type: "text/csv" })), `${base}_kelvin.csv`);
  }
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button type="button" variant="outline" size="sm">
          <Download aria-hidden /> This frame
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="min-w-60">
        <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">{fmtTime(frame.t)}</DropdownMenuLabel>
        <DropdownMenuItem onSelect={() => save(`data:image/png;base64,${frame.image.png_b64}`, `${base}.png`)}>
          Image (PNG)
        </DropdownMenuItem>
        <DropdownMenuItem disabled={!codes} onSelect={csv}>
          Brightness temperature (CSV, K, 8-bit)
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => void exportTimeline({ ...query, sensor, latlon: regionLatLon(cfg, query) }, "nc").catch(() => null)}>
          Whole sequence, exact BT (NetCDF)
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** Seek bar: tall ticks are real scans, short ones model frames; the band marks a model frame's sources. */
function Scrubber({
  frames,
  current,
  sources,
  hiddenKind,
  onSeek,
}: {
  frames: TimelineFrame[];
  current: string;
  sources: string[];
  hiddenKind: "interpolated" | null;
  onSeek: (t: string) => void;
}) {
  const trackRef = useRef<HTMLDivElement>(null);
  const dragging = useRef(false);
  const [hover, setHover] = useState<number | null>(null);
  const n = frames.length;
  const pos = (i: number) => (n < 2 ? 50 : (i / (n - 1)) * 100);
  const ci = Math.max(0, frames.findIndex((f) => f.t === current));
  const allowed = frames.map((f, i) => (hiddenKind === f.kind ? -1 : i)).filter((i) => i >= 0);
  const src = sources.map((t) => frames.findIndex((f) => f.t === t)).filter((i) => i >= 0);

  function indexAt(clientX: number): number {
    const r = trackRef.current!.getBoundingClientRect();
    const raw = Math.round(Math.min(1, Math.max(0, (clientX - r.left) / r.width)) * (n - 1));
    return allowed.reduce((best, i) => (Math.abs(i - raw) < Math.abs(best - raw) ? i : best), allowed[0] ?? 0);
  }
  function step(d: number) {
    const k = allowed.indexOf(ci);
    const next = allowed[Math.min(allowed.length - 1, Math.max(0, (k < 0 ? 0 : k) + d))];
    if (next !== undefined) onSeek(frames[next].t);
  }

  return (
    <div
      ref={trackRef}
      role="slider"
      tabIndex={0}
      aria-label="Seek"
      aria-valuemin={1}
      aria-valuemax={n}
      aria-valuenow={ci + 1}
      aria-valuetext={`${fmtTime(current)}, ${frames[ci]?.kind === "native" ? "observed" : "generated"}`}
      className="relative h-8 flex-1 cursor-pointer touch-none rounded outline-none select-none focus-visible:ring-2 focus-visible:ring-ring"
      onPointerDown={(e) => {
        dragging.current = true;
        e.currentTarget.setPointerCapture(e.pointerId);
        onSeek(frames[indexAt(e.clientX)].t);
      }}
      onPointerMove={(e) => {
        const i = indexAt(e.clientX);
        setHover(i);
        if (dragging.current) onSeek(frames[i].t);
      }}
      onPointerUp={() => {
        dragging.current = false;
      }}
      onPointerLeave={() => setHover(null)}
      onKeyDown={(e) => {
        if (e.key === "ArrowRight" || e.key === "ArrowUp") step(1);
        else if (e.key === "ArrowLeft" || e.key === "ArrowDown") step(-1);
        else if (e.key === "Home") onSeek(frames[allowed[0]].t);
        else if (e.key === "End") onSeek(frames[allowed[allowed.length - 1]].t);
        else return;
        e.preventDefault();
        e.stopPropagation();
      }}
    >
      <div aria-hidden className="absolute inset-x-0 top-1/2 h-1 -translate-y-1/2 rounded-full bg-muted" />
      <div aria-hidden className="absolute top-1/2 left-0 h-1 -translate-y-1/2 rounded-full bg-primary/70" style={{ width: `${pos(ci)}%` }} />
      {src.length === 2 ? (
        <div
          aria-hidden
          className="absolute top-1/2 h-3 -translate-y-1/2 rounded-sm bg-chart-2/20"
          style={{ left: `${pos(Math.min(...src))}%`, width: `${pos(Math.max(...src)) - pos(Math.min(...src))}%` }}
        />
      ) : null}
      {frames.map((f, i) => (
        <span
          key={f.t}
          aria-hidden
          className={cn(
            "absolute top-1/2 w-0.5 -translate-x-1/2 -translate-y-1/2 rounded-full",
            f.kind === "native" ? "h-4 bg-foreground/55" : "h-2.5 bg-chart-2",
            hiddenKind === f.kind && "opacity-25",
          )}
          style={{ left: `${pos(i)}%` }}
        />
      ))}
      <span
        aria-hidden
        className="absolute top-1/2 size-4 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-background bg-primary shadow ring-4 ring-primary/20"
        style={{ left: `${pos(ci)}%` }}
      />
      {hover !== null ? (
        <span
          aria-hidden
          className="pointer-events-none absolute -top-7 -translate-x-1/2 rounded border bg-popover px-1.5 py-0.5 font-mono text-[11px] whitespace-nowrap shadow-sm"
          style={{ left: `${pos(hover)}%` }}
        >
          {fmtClock(frames[hover].t)} {frames[hover].kind === "native" ? "scan" : "model"}
        </span>
      ) : null}
    </div>
  );
}
