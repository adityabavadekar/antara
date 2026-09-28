"use client";

import { ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight, Download, Keyboard, Pause, Play, RefreshCw } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { LabeledSelect } from "@/components/layout/labeled-select";
import { Panel, Unavailable } from "@/components/layout/panel";
import { Status } from "@/components/layout/status";
import { ColormapLegend } from "@/components/thermal/colormap-legend";
import { FrameKind } from "@/components/thermal/frame-kind";
import { ThermalImage } from "@/components/thermal/thermal-image";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { apiDetail, errorMessage, type SensorFrames, type Timeline, type TimelineFrame } from "@/lib/api";
import { exportTimeline, fmtLocal, isMissingEndpoint, progressText, type Progress } from "@/lib/api-workspace";
import { fmtClock, fmtNum, fmtTime, sensorLabel } from "@/lib/format";
import type { SensorOption } from "@/lib/sensors";
import { cn } from "@/lib/utils";
import { ProgressLine } from "@/features/inference/components/progress-line";
import { WorkspaceColumns } from "@/features/inference/components/workspace-columns";
import { intParam, oneOf } from "@/features/inference/lib/params";
import { useUrlState } from "@/features/inference/lib/url-state";
import { TickRail } from "@/features/timeline/components/tick-rail";

const COUNTS = [4, 5, 6, 7, 8, 9, 10, 11, 12] as const;
const SIZES = [256, 384, 512] as const;
/** Playback rate in minutes of sequence per wall-clock second. Holding this fixed makes
 *  native-only and densified playback cover the same time in the same wall time, so the
 *  comparison isolates smoothness. */
const RATES = [30, 60, 120, 240] as const;
const LATEST = "__latest__";

export type Cadence = "native" | "dense";
type Query = { sensor: string; start: string | null; count: number; size: number };
type Loaded = { key: string; data: Timeline | null; error: string | null };
type FramesList = { sensor: string; times: string[]; error: string | null };

const keyOf = (q: Query) => `${q.sensor}|${q.start ?? ""}|${q.count}|${q.size}`;

export function TimelinePlayer({
  sensors,
  sensorNote,
  params,
}: {
  sensors: SensorOption[];
  sensorNote: string | null;
  params: Record<string, string>;
}) {
  const initialSensor = sensors.some((s) => s.id === params.sensor)
    ? params.sensor
    : (sensors.find((s) => s.id === "insat3ds")?.id ?? sensors[0]?.id ?? "insat3ds");
  const initialQuery: Query = {
    sensor: initialSensor,
    start: params.start && !Number.isNaN(Date.parse(params.start)) ? params.start : null,
    count: intParam(params.count, COUNTS) ?? 6,
    size: intParam(params.size, SIZES) ?? 384,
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
    apiDetail<Timeline>(`/v1/timeline/${encodeURIComponent(query.sensor)}?${q}`)
      .then((data) => live && setLoaded({ key: reqKey, data, error: null }))
      .catch((e) => live && setLoaded({ key: reqKey, data: null, error: errorMessage(e) }));
    return () => {
      live = false;
    };
  }, [query, reqKey]);

  // Local frames for the start picker, newest first.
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
          onValueChange={(v) => setDraft((d) => ({ ...d, sensor: v, start: null }))}
          options={sensors.map((s) => ({ value: s.id, label: sensorLabel(s.id) }))}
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
            options={SIZES.map((s) => ({ value: String(s), label: `${s} px` }))}
          />
        </div>
        <Button type="submit" className="w-full" disabled={loading} aria-describedby="tl-load-status">
          <RefreshCw aria-hidden /> Load sequence
        </Button>
        <div id="tl-load-status" aria-live="polite" className="space-y-2 text-xs text-ink-muted">
          {loading ? (
            <ProgressLine
              label={`Densifying ${query.count} ${sensorLabel(query.sensor)} frames: ${query.count - 1} model runs on the server`}
              fraction={null}
            />
          ) : null}
          {loading ? <p>Disabled: a sequence is loading.</p> : null}
          {!listLoading && list?.error ? (
            <Status tone="bad" className="whitespace-normal">Start list unavailable: {list.error}</Status>
          ) : null}
          {!listLoading && !list?.error && !times.length ? (
            <p>No local frames for {sensorLabel(draft.sensor)}; only &ldquo;latest&rdquo; is offered. Run the ingest DAG to fetch frames.</p>
          ) : null}
          {sensorNote ? <p>Sensor list from params.yaml; the corpus index could not be read ({sensorNote}).</p> : null}
        </div>
      </form>
      <KeyHints />
    </div>
  );

  const frameCount = data?.frames.length ?? 0;

  return (
    <div>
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
              <p className="px-3 py-3 text-sm text-ink-muted">
                No sequence loaded. Frame details, provenance and export appear once a sequence loads.
              </p>
            ),
          }}
        >
          <div aria-live="polite" aria-busy={loading}>
            {loading ? (
              <div className="space-y-3 border border-rule bg-surface p-4">
                <ProgressLine label="Densifying the sequence on the server" fraction={null} />
                <Skeleton className="mx-auto aspect-square w-full max-w-lg rounded-none" />
              </div>
            ) : loaded?.error ? (
              <Panel title="Sequence unavailable" id="tl-error">
                <Unavailable>{loaded.error}. Pick another sensor or start time on the left and load again.</Unavailable>
              </Panel>
            ) : (
              <Panel title="No frames" id="tl-empty">
                <Unavailable>
                  The API returned an empty sequence for {sensorLabel(query.sensor)}. Choose an earlier start, or fetch
                  frames with the ingest DAG.
                </Unavailable>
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
      <h3 id="tl-keys" className="mb-1.5 flex items-center gap-1.5 font-semibold text-ink uppercase">
        <Keyboard aria-hidden className="size-3.5" /> Keyboard
      </h3>
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1">
        <dt><kbd className="border border-rule px-1 font-mono">←</kbd> <kbd className="border border-rule px-1 font-mono">→</kbd></dt>
        <dd>Previous, next frame</dd>
        <dt><kbd className="border border-rule px-1 font-mono">Space</kbd></dt>
        <dd>Play or pause</dd>
        <dt><kbd className="border border-rule px-1 font-mono">Home</kbd> <kbd className="border border-rule px-1 font-mono">End</kbd></dt>
        <dd>First, last frame</dd>
      </dl>
      <p className="mt-1.5">Active anywhere on the page except while typing or in a menu.</p>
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
        actions={
          <span className="text-xs text-ink-muted tabular">
            {data.cadence_min} min native → {data.densified_cadence_min} min densified
          </span>
        }
      >
        <div data-dim className={cn(loading && "opacity-60")}>
          <div className="grid gap-4 p-4 md:grid-cols-[minmax(0,1fr)_auto] md:items-end">
            <div>
              <p className="font-mono text-2xl leading-tight text-ink tabular" aria-live={playing ? "off" : "polite"}>
                {fmtTime(frame.t)}
              </p>
              <p className="text-xs text-ink-muted">
                <span className="sr-only">Viewer local time: </span>
                {fmtLocal(frame.t)} · frame {allIdx + 1} of {all.length}
              </p>
            </div>
            <FrameKind kind={frame.kind} className="justify-self-start md:justify-self-end" />
          </div>

          <figure className="px-4">
            <div
              className={cn(
                "relative mx-auto max-w-xl border-2",
                frame.kind === "native" ? "border-primary" : "border-dashed border-chart-2",
              )}
            >
              <ThermalImage
                image={frame.image}
                alt={`${frame.kind === "native" ? "Observed" : "Interpolated"} frame at ${fmtTime(frame.t)}, ${where}`}
              />
              <FrameKind kind={frame.kind} className="absolute top-2 left-2" />
            </div>
            <figcaption className="mx-auto mt-2 max-w-xl text-xs text-ink-muted">
              {frame.kind === "interpolated" && sources.length === 2
                ? `Synthesized from the native frames at ${sources.map(fmtClock).join(" and ")} UTC; both are marked on the rail.`
                : frame.kind === "native"
                  ? "Observed by the sensor."
                  : "Synthesized frame."}
            </figcaption>
          </figure>

          <div className="mt-4 flex flex-wrap items-end gap-3 border-t border-rule px-4 py-3">
            <div role="group" aria-label="Transport" className="flex items-center gap-1.5">
              <Button type="button" variant="outline" size="icon" aria-label="First frame" aria-keyshortcuts="Home" title="First frame (Home)" onClick={() => go(0)}>
                <ChevronsLeft aria-hidden />
              </Button>
              <Button type="button" variant="outline" size="icon" aria-label="Previous frame" aria-keyshortcuts="ArrowLeft" title="Previous frame (←)" onClick={() => go(idx - 1)}>
                <ChevronLeft aria-hidden />
              </Button>
              <Button
                type="button"
                size="icon"
                aria-label={playing ? "Pause" : "Play"}
                aria-pressed={playing}
                aria-keyshortcuts="Space"
                title={`${playing ? "Pause" : "Play"} (Space)`}
                onClick={() => setPlaying((p) => !p)}
              >
                {playing ? <Pause aria-hidden /> : <Play aria-hidden />}
              </Button>
              <Button type="button" variant="outline" size="icon" aria-label="Next frame" aria-keyshortcuts="ArrowRight" title="Next frame (→)" onClick={() => go(idx + 1)}>
                <ChevronRight aria-hidden />
              </Button>
              <Button type="button" variant="outline" size="icon" aria-label="Last frame" aria-keyshortcuts="End" title="Last frame (End)" onClick={() => go(visible.length - 1)}>
                <ChevronsRight aria-hidden />
              </Button>
            </div>

            <LabeledSelect
              id="tl-rate"
              label="Speed"
              value={String(view.rate)}
              onValueChange={(v) => onView({ ...view, i: allIdx, rate: Number(v) })}
              options={RATES.map((r) => ({ value: String(r), label: `${r} min / s` }))}
              className="w-32"
            />

            <fieldset className="min-w-0">
              <legend className="mb-1 text-xs text-ink-muted">Cadence</legend>
              <div className="flex flex-wrap border border-rule">
                <CadenceOption
                  checked={view.cadence === "native"}
                  onSelect={() => onView({ ...view, i: allIdx, cadence: "native" })}
                  label={`${fmtNum(data.cadence_min, 0)} min`}
                  sub="native"
                />
                <CadenceOption
                  checked={view.cadence === "dense"}
                  onSelect={() => onView({ ...view, i: allIdx, cadence: "dense" })}
                  label={`${fmtNum(data.densified_cadence_min, data.densified_cadence_min % 1 ? 1 : 0)} min`}
                  sub="densified"
                />
                <CadenceOption
                  checked={false}
                  disabled
                  onSelect={() => undefined}
                  label={`${fmtNum(second, second % 1 ? 1 : 0)} min`}
                  sub="needs a second densification pass"
                />
              </div>
            </fieldset>
            <p className="basis-full text-xs text-ink-muted">
              {step} min per step, {fmtNum(intervalMs, 0)} ms per frame at this speed. Playback never starts on its
              own. Shortcuts: <kbd className="font-mono">Space</kbd> play, <kbd className="font-mono">←</kbd>/
              <kbd className="font-mono">→</kbd> step, <kbd className="font-mono">Home</kbd>/<kbd className="font-mono">End</kbd>.
            </p>
          </div>

          <TickRail
            frames={all}
            current={frame.t}
            sources={sources}
            feeds={feeds}
            hiddenKind={nativeOnly ? "interpolated" : null}
            onSelect={(t) => setCurrentT(t)}
            onTogglePlay={() => setPlaying((p) => !p)}
            cadenceLabel={`${data.cadence_min} min`}
          />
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
          {disabled ? `Disabled: ${sub}` : sub}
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
        { sensor: data.sensor, start: data.frames[0]?.t ?? query.start, count: query.count, size: query.size },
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
      ? `Needs API update: GET /v1/timeline/${data.sensor}/export is not on this API`
      : exp.kind === "busy"
        ? "An export is in progress"
        : null;

  return (
    <div className="divide-y divide-rule text-sm">
      <section aria-labelledby="tl-f-now" className="space-y-1.5 p-3">
        <h3 id="tl-f-now" className="text-xs font-semibold text-ink uppercase">Current frame</h3>
        <FrameKind kind={frame.kind} />
        <p className="font-mono text-base text-ink tabular">{fmtTime(frame.t)}</p>
        <p className="text-xs text-ink-muted">{fmtLocal(frame.t)}</p>
        <p className="text-xs text-ink-muted">Frame {allIdx + 1} of {data.frames.length}</p>
      </section>

      <section aria-labelledby="tl-f-prov" className="space-y-1.5 p-3">
        <h3 id="tl-f-prov" className="text-xs font-semibold text-ink uppercase">Provenance</h3>
        {frame.kind === "interpolated" ? (
          sources.length === 2 ? (
            <p className="text-ink">
              Synthesized by the model from the native frames at{" "}
              <span className="font-mono tabular">{fmtClock(sources[0])}</span> and{" "}
              <span className="font-mono tabular">{fmtClock(sources[1])}</span> UTC, marked &ldquo;source&rdquo; on the rail.
            </p>
          ) : (
            <p className="text-ink-muted">Source frames are outside this sequence.</p>
          )
        ) : feeds.length ? (
          <p className="text-ink">
            Observed. Input to the interpolated frame{feeds.length > 1 ? "s" : ""} at{" "}
            {feeds.map((t, i) => (
              <span key={t}>
                {i ? " and " : ""}
                <span className="font-mono tabular">{fmtClock(t)}</span>
              </span>
            ))}{" "}
            UTC.
          </p>
        ) : (
          <p className="text-ink">Observed. No interpolated neighbour: the adjacent gap was skipped or this is the only frame.</p>
        )}
      </section>

      <section aria-labelledby="tl-f-seq">
        <h3 id="tl-f-seq" className="px-3 pt-3 pb-1 text-xs font-semibold text-ink uppercase">Sequence</h3>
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
        <h3 id="tl-f-skip" className="mb-1.5 text-xs font-semibold text-ink uppercase">Skipped pairs ({skipped.length})</h3>
        {skipped.length ? (
          <ul className="space-y-1.5">
            {skipped.map((s) => (
              <li key={s.t0} className="text-xs">
                <span className="font-mono text-ink tabular">
                  {fmtClock(s.t0)} → {fmtClock(s.t2)}
                </span>
                <span className="block text-ink-muted">{s.reason}: not interpolated, a granule is missing</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-ink-muted">None: every consecutive pair was one cadence apart and got a synthesized midpoint.</p>
        )}
      </section>

      <section aria-labelledby="tl-f-export" className="space-y-2 p-3">
        <h3 id="tl-f-export" className="text-xs font-semibold text-ink uppercase">Export sequence</h3>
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
                  : `Server is rendering the ${exp.format === "gif" ? "animation" : "NetCDF file"}; this reruns the densification`
              }
              fraction={exp.progress?.total ? exp.progress.loaded / exp.progress.total : null}
            />
          ) : blocker ? (
            <p>Disabled: {blocker}.</p>
          ) : exp.kind === "done" ? (
            <Status tone="good">Saved {exp.name}</Status>
          ) : exp.kind === "error" ? (
            <Status tone="bad" className="whitespace-normal">{exp.message}</Status>
          ) : (
            <p>GIF: thermal colormap, frame labels burned in, interpolated frames marked. NetCDF: time axis with a synthesized flag.</p>
          )}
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
