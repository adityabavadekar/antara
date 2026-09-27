"use client";

import { ChevronLeft, ChevronRight, Loader2, Pause, Play, RefreshCw } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { LabeledSelect } from "@/components/layout/labeled-select";
import { Panel, Unavailable } from "@/components/layout/panel";
import { ColormapLegend } from "@/components/thermal/colormap-legend";
import { ThermalImage } from "@/components/thermal/thermal-image";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Slider } from "@/components/ui/slider";
import { apiDetail, errorMessage, type Timeline, type TimelineFrame } from "@/lib/api";
import { fmtClock, fmtNum, fmtTime, sensorLabel } from "@/lib/format";
import type { SensorOption } from "@/lib/sensors";
import { cn } from "@/lib/utils";
import { FrameKind } from "@/components/thermal/frame-kind";

const COUNTS = [4, 5, 6, 7, 8, 9, 10, 11, 12];
const SIZES = [256, 384, 512];
/** Playback rate in minutes of sequence per wall-clock second. Holding this fixed makes
 *  native-only and densified playback cover the same time in the same wall time, so the
 *  comparison isolates smoothness. */
const RATES = [30, 60, 120, 240];

type Query = { sensor: string; count: number; size: number };
type Loaded = { key: string; data: Timeline | null; error: string | null };

const keyOf = (q: Query) => `${q.sensor}|${q.count}|${q.size}`;

export function TimelinePlayer({ sensors, sensorNote }: { sensors: SensorOption[]; sensorNote: string | null }) {
  const initialSensor = sensors.find((s) => s.id === "insat3ds")?.id ?? sensors[0]?.id ?? "insat3ds";
  const [draft, setDraft] = useState<Query>({ sensor: initialSensor, count: 6, size: 384 });
  const [query, setQuery] = useState<Query>(draft);
  const [nonce, setNonce] = useState(0);
  const [loaded, setLoaded] = useState<Loaded | null>(null);

  const reqKey = `${keyOf(query)}|${nonce}`;
  useEffect(() => {
    let live = true;
    const q = new URLSearchParams({ count: String(query.count), size: String(query.size) });
    apiDetail<Timeline>(`/v1/timeline/${encodeURIComponent(query.sensor)}?${q}`)
      .then((data) => live && setLoaded({ key: reqKey, data, error: null }))
      .catch((e) => live && setLoaded({ key: reqKey, data: null, error: errorMessage(e) }));
    return () => {
      live = false;
    };
  }, [query, reqKey]);

  const loading = loaded?.key !== reqKey;
  // Keep the previous sequence visible (dimmed) while a new one loads.
  const data = loaded?.data ?? null;

  return (
    <div className="space-y-4">
      <Panel title="Sequence" id="tl-controls">
        <form
          className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)_minmax(0,1fr)_auto] lg:items-end"
          onSubmit={(e) => {
            e.preventDefault();
            setQuery(draft);
            setNonce((n) => n + 1);
          }}
        >
          <LabeledSelect
            id="tl-sensor"
            label="Sensor"
            value={draft.sensor}
            onValueChange={(v) => setDraft((d) => ({ ...d, sensor: v }))}
            options={sensors.map((s) => ({ value: s.id, label: sensorLabel(s.id) }))}
          />
          <LabeledSelect
            id="tl-count"
            label="Native frames"
            value={String(draft.count)}
            onValueChange={(v) => setDraft((d) => ({ ...d, count: Number(v) }))}
            options={COUNTS.map((c) => ({ value: String(c), label: `${c} latest` }))}
          />
          <LabeledSelect
            id="tl-size"
            label="Crop size"
            value={String(draft.size)}
            onValueChange={(v) => setDraft((d) => ({ ...d, size: Number(v) }))}
            options={SIZES.map((s) => ({ value: String(s), label: `${s} px` }))}
          />
          <Button type="submit" disabled={loading} className="sm:col-span-2 lg:col-span-1">
            {loading ? (
              <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" />
            ) : (
              <RefreshCw aria-hidden />
            )}
            {loading ? "Densifying" : "Load sequence"}
          </Button>
        </form>
        {sensorNote ? (
          <p className="border-t border-rule px-4 py-2 text-xs text-ink-muted">
            Sensor list from params.yaml; the corpus index could not be read ({sensorNote}).
          </p>
        ) : null}
      </Panel>

      <div aria-live="polite" aria-busy={loading}>
        {loading ? (
          <p className="sr-only">
            Densifying {query.count} {sensorLabel(query.sensor)} frames, please wait.
          </p>
        ) : null}
        {!loading && loaded?.error ? (
          <Panel title="Sequence unavailable" id="tl-error">
            <Unavailable>{loaded.error}</Unavailable>
          </Panel>
        ) : null}
        {loading && !data ? (
          <div className="border border-rule bg-surface p-4">
            <Skeleton className="aspect-square w-full max-w-md rounded-none" />
          </div>
        ) : null}
      </div>

      {data ? (
        <div className={cn(loading && "opacity-60")}>
          {data.frames.length ? (
            <Player key={loaded?.key} data={data} />
          ) : (
            <Panel title="No frames" id="tl-empty">
              <Unavailable>The API returned an empty sequence.</Unavailable>
            </Panel>
          )}
        </div>
      ) : null}
    </div>
  );
}

function Player({ data }: { data: Timeline }) {
  const [nativeOnly, setNativeOnly] = useState(false);
  const [currentT, setCurrentT] = useState(data.frames[0].t);
  const [playing, setPlaying] = useState(false);
  const [rate, setRate] = useState(60);
  const stripRef = useRef<HTMLOListElement>(null);

  const visible = useMemo(
    () => (nativeOnly ? data.frames.filter((f) => f.kind === "native") : data.frames),
    [data.frames, nativeOnly],
  );
  const idx = useMemo(() => nearestIndex(visible, currentT), [visible, currentT]);
  const frame = visible[idx];
  const step = nativeOnly ? data.cadence_min : data.densified_cadence_min;
  const intervalMs = Math.max(80, (step / rate) * 1000);

  // Provenance: an interpolated frame was made from its two native neighbours.
  const sources = useMemo(() => {
    if (frame.kind !== "interpolated") return new Set<string>();
    const all = data.frames;
    const at = all.findIndex((f) => f.t === frame.t);
    return new Set([all[at - 1]?.t, all[at + 1]?.t].filter(Boolean) as string[]);
  }, [frame, data.frames]);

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

  // Keep the current thumbnail in view by scrolling the strip only, never the page.
  useEffect(() => {
    const strip = stripRef.current;
    const item = strip?.querySelector<HTMLElement>(`[data-t="${CSS.escape(frame.t)}"]`);
    if (!strip || !item) return;
    const left = item.offsetLeft - strip.offsetLeft;
    if (left < strip.scrollLeft || left + item.offsetWidth > strip.scrollLeft + strip.clientWidth) {
      strip.scrollLeft = left - strip.clientWidth / 2 + item.offsetWidth / 2;
    }
  }, [frame.t]);

  const go = (i: number) => setCurrentT(visible[(i + visible.length) % visible.length].t);

  function onKey(e: React.KeyboardEvent) {
    const target = e.target as HTMLElement;
    if (target.closest("[role=slider],select,input,[role=combobox]")) return;
    if (e.key === " " || e.key === "k") {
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
      go(visible.length - 1);
    }
  }

  const nNative = data.frames.filter((f) => f.kind === "native").length;
  const nInterp = data.frames.length - nNative;
  const where = `${sensorLabel(data.sensor)}, ${data.crop.size} px crop at row ${data.crop.row}, col ${data.crop.col}`;
  const skipped = data.skipped_pairs ?? [];

  return (
    <div className="space-y-4">
      <Panel
        title={`${sensorLabel(data.sensor)} · ${nNative} native + ${nInterp} interpolated`}
        id="tl-player"
        actions={
          <span className="text-xs text-ink-muted tabular">
            {data.cadence_min} min native → {data.densified_cadence_min} min densified ·{" "}
            {fmtNum(data.latency_ms, 0)} ms
          </span>
        }
      >
        <div
          role="group"
          aria-label="Sequence player"
          aria-keyshortcuts="Space ArrowLeft ArrowRight Home End"
          tabIndex={0}
          onKeyDown={onKey}
          className="grid gap-4 p-4 outline-none focus-visible:ring-2 focus-visible:ring-ring lg:grid-cols-[minmax(0,32rem)_minmax(0,1fr)]"
        >
          <figure className="min-w-0">
            <div
              className={cn(
                "relative border-2",
                frame.kind === "native" ? "border-primary" : "border-dashed border-chart-2",
              )}
            >
              <ThermalImage
                image={frame.image}
                alt={`${frame.kind === "native" ? "Observed" : "Interpolated"} frame at ${fmtTime(frame.t)}, ${where}`}
              />
              <FrameKind kind={frame.kind} className="absolute top-2 left-2" />
            </div>
            <figcaption className="mt-2">
              <span className="block font-mono text-lg text-ink tabular">{fmtTime(frame.t)}</span>
              <span className="text-xs text-ink-muted">
                Frame {idx + 1} of {visible.length}
                {frame.kind === "interpolated" && sources.size
                  ? ` · made from ${[...sources].map(fmtClock).join(" and ")}`
                  : ""}
              </span>
            </figcaption>
          </figure>

          <div className="min-w-0 space-y-4">
            <div className="flex flex-wrap items-center gap-2">
              <Button type="button" variant="outline" size="icon" aria-label="Previous frame" onClick={() => go(idx - 1)}>
                <ChevronLeft aria-hidden />
              </Button>
              <Button
                type="button"
                size="icon"
                aria-label={playing ? "Pause" : "Play"}
                aria-pressed={playing}
                onClick={() => setPlaying((p) => !p)}
              >
                {playing ? <Pause aria-hidden /> : <Play aria-hidden />}
              </Button>
              <Button type="button" variant="outline" size="icon" aria-label="Next frame" onClick={() => go(idx + 1)}>
                <ChevronRight aria-hidden />
              </Button>
              <LabeledSelect
                id="tl-rate"
                label="Playback rate"
                value={String(rate)}
                onValueChange={(v) => setRate(Number(v))}
                options={RATES.map((r) => ({ value: String(r), label: `${r} min / s` }))}
                className="ml-auto w-32"
              />
            </div>

            <div>
              <label id="tl-scrub-label" className="text-xs text-ink-muted">
                Frame
              </label>
              <Slider
                aria-labelledby="tl-scrub-label"
                className="mt-2"
                min={0}
                max={Math.max(0, visible.length - 1)}
                step={1}
                value={[idx]}
                onValueChange={([v]) => go(v)}
              />
            </div>

            <label className="flex items-start gap-2 text-sm text-ink">
              <input
                type="checkbox"
                checked={nativeOnly}
                onChange={(e) => setNativeOnly(e.target.checked)}
                className="mt-0.5 size-4 accent-primary"
              />
              <span>
                Show only native frames
                <span className="block text-xs text-ink-muted">
                  {nativeOnly ? `${data.cadence_min}` : `${data.densified_cadence_min}`}-min steps,{" "}
                  {fmtNum(intervalMs, 0)} ms per frame at this rate
                </span>
              </span>
            </label>

            <p className="text-xs text-ink-muted">
              Keys when the player is focused: <kbd className="font-mono">Space</kbd> play/pause,{" "}
              <kbd className="font-mono">←</kbd>/<kbd className="font-mono">→</kbd> step,{" "}
              <kbd className="font-mono">Home</kbd>/<kbd className="font-mono">End</kbd> first/last.
            </p>

            <ColormapLegend kind="bt" vmin={frame.image.vmin_k} vmax={frame.image.vmax_k} />
          </div>
        </div>

        <ol
          ref={stripRef}
          aria-label="Filmstrip"
          className="flex gap-2 overflow-x-auto border-t border-rule p-4"
        >
          {data.frames.map((f) => {
            const current = f.t === frame.t;
            const hidden = nativeOnly && f.kind !== "native";
            const source = sources.has(f.t);
            return (
              <li key={f.t} data-t={f.t} className={cn("w-20 shrink-0 sm:w-24", hidden && "opacity-30")}>
                <button
                  type="button"
                  disabled={hidden}
                  onClick={() => setCurrentT(f.t)}
                  aria-current={current ? "true" : undefined}
                  aria-label={`${f.kind === "native" ? "Native" : "Interpolated"} frame ${fmtTime(f.t)}${source ? ", source of the current frame" : ""}`}
                  className={cn(
                    "block w-full border-2 outline-none focus-visible:ring-2 focus-visible:ring-ring",
                    current ? "border-ink" : f.kind === "native" ? "border-primary/50" : "border-dashed border-chart-2/60",
                  )}
                >
                  <ThermalImage image={f.image} alt="" />
                </button>
                <div className="mt-1 flex flex-col items-start gap-1">
                  <FrameKind kind={f.kind} />
                  <span className={cn("font-mono text-[11px] tabular", current ? "text-ink" : "text-ink-muted")}>
                    {fmtClock(f.t)}
                    {source ? <span className="ml-1 font-sans font-medium text-ink">source</span> : null}
                  </span>
                </div>
              </li>
            );
          })}
        </ol>
      </Panel>

      <Panel title={`Skipped pairs (${skipped.length})`} id="tl-skipped">
        {skipped.length ? (
          <ul className="divide-y divide-rule text-sm">
            {skipped.map((s) => (
              <li key={s.t0} className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-2">
                <span className="font-mono text-xs">
                  {fmtTime(s.t0)} → {fmtTime(s.t2)}
                </span>
                <span className="text-ink-muted">{s.reason}: not interpolated, a granule is missing</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="px-4 py-3 text-sm text-ink-muted">
            None: every consecutive pair was exactly one cadence apart and got a synthesized midpoint.
          </p>
        )}
      </Panel>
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
