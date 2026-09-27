"use client";

import { Crosshair, Loader2, Play, RotateCcw } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { LabeledSelect } from "@/components/layout/labeled-select";
import { Panel, Unavailable } from "@/components/layout/panel";
import { CompareViewport } from "@/components/thermal/compare-viewport";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import {
  apiDetail,
  errorMessage,
  interpolateIndexed,
  type FramePair,
  type InterpolateIndexedResponse,
  type SensorFrames,
} from "@/lib/api";
import { fmtInt, fmtNum, fmtTime, sensorLabel } from "@/lib/format";
import type { SensorOption } from "@/lib/sensors";
import { MetricsTable } from "@/features/inference/components/metrics-table";

const SIZES = [256, 384, 512] as const;

type FramesState = { sensor: string; data: SensorFrames | null; error: string | null };

const pairKey = (p: FramePair) => `${p.t0}|${p.gap_min}`;

export function InferenceWorkbench({
  sensors,
  sensorNote,
}: {
  sensors: SensorOption[];
  sensorNote: string | null;
}) {
  const initial =
    sensors.find((s) => s.id === "insat3ds" && (s.frames_local ?? 1) > 0)?.id ??
    sensors.find((s) => (s.frames_local ?? 1) > 0)?.id ??
    sensors[0]?.id ??
    "insat3ds";
  const [sensor, setSensor] = useState(initial);
  const [frames, setFrames] = useState<FramesState | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [size, setSize] = useState<number>(512);
  const [row, setRow] = useState("");
  const [col, setCol] = useState("");
  const [result, setResult] = useState<InterpolateIndexedResponse | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const runSeq = useRef(0);

  // Frame list per sensor. Loading is derived (frames belong to another sensor), so the
  // effect only writes state once the request settles.
  useEffect(() => {
    let live = true;
    apiDetail<SensorFrames>(`/v1/frames/${encodeURIComponent(sensor)}?limit=200`)
      .then((data) => live && setFrames({ sensor, data, error: null }))
      .catch((e) => live && setFrames({ sensor, data: null, error: errorMessage(e) }));
    return () => {
      live = false;
    };
  }, [sensor]);

  const framesLoading = frames?.sensor !== sensor;
  const data = framesLoading ? null : frames?.data;
  const pairs = useMemo(() => [...(data?.pairs ?? [])].reverse(), [data]); // newest first
  const pair = pairs.find((p) => pairKey(p) === selected) ?? pairs[0] ?? null;

  const center = parseCenter(row, col);
  const centerInvalid = (row !== "" || col !== "") && center === null;

  async function run(overrideCenter?: [number, number] | null) {
    if (!pair) return;
    const seq = ++runSeq.current;
    setRunning(true);
    setRunError(null);
    try {
      const res = await interpolateIndexed({
        sensor,
        t0: pair.t0,
        gap_min: pair.gap_min,
        center: overrideCenter === undefined ? center : overrideCenter,
        size,
        include_arrays: true,
      });
      if (seq === runSeq.current) setResult(res);
    } catch (e) {
      if (seq === runSeq.current) setRunError(errorMessage(e));
    } finally {
      if (seq === runSeq.current) setRunning(false);
    }
  }

  /** Clicking a frame (or Enter on a probed pixel) re-centres the crop there. `crop.row/col`
   *  is the window's top-left corner in full-frame pixels; fx/fy are fractions of the crop. */
  function recenter(fx: number, fy: number) {
    if (!result || running) return;
    const { row: r0, col: c0, size: s } = result.crop;
    const next: [number, number] = [Math.round(r0 + fy * s), Math.round(c0 + fx * s)];
    setRow(String(next[0]));
    setCol(String(next[1]));
    void run(next);
  }

  const sensorOptions = sensors.map((s) => ({
    value: s.id,
    label:
      s.frames_local === null
        ? sensorLabel(s.id)
        : `${sensorLabel(s.id)} · ${fmtInt(s.frames_local)} local frames`,
  }));
  const pairOptions = pairs.map((p) => ({
    value: pairKey(p),
    label: `${fmtTime(p.t0)} +${p.gap_min} min${p.has_truth ? " · truth" : ""}`,
  }));

  return (
    <div className="space-y-4">
      <Panel title="Frame pair" id="inf-controls">
        <form
          className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)_8rem_minmax(0,1.2fr)_auto] lg:items-end"
          onSubmit={(e) => {
            e.preventDefault();
            void run();
          }}
        >
          <LabeledSelect
            id="inf-sensor"
            label="Sensor"
            value={sensor}
            onValueChange={(v) => {
              setSensor(v);
              setSelected(null);
              setResult(null);
              setRunError(null);
            }}
            options={sensorOptions}
          />
          <LabeledSelect
            id="inf-pair"
            label="Pair (T0, gap), newest first"
            value={pair ? pairKey(pair) : undefined}
            onValueChange={setSelected}
            options={pairOptions}
            disabled={framesLoading || !pairs.length}
            placeholder={framesLoading ? "Loading frames..." : "No local pairs"}
          />
          <LabeledSelect
            id="inf-size"
            label="Crop size"
            value={String(size)}
            onValueChange={(v) => setSize(Number(v))}
            options={SIZES.map((s) => ({ value: String(s), label: `${s} px` }))}
          />
          <fieldset className="flex min-w-0 flex-col gap-1">
            <legend className="mb-1 text-xs text-ink-muted">Crop centre (blank = frame centre)</legend>
            <div className="flex gap-2">
              <label className="sr-only" htmlFor="inf-row">
                Centre row
              </label>
              <Input
                id="inf-row"
                inputMode="numeric"
                placeholder="row"
                value={row}
                onChange={(e) => setRow(e.target.value)}
                aria-invalid={centerInvalid || undefined}
                className="bg-surface tabular"
              />
              <label className="sr-only" htmlFor="inf-col">
                Centre column
              </label>
              <Input
                id="inf-col"
                inputMode="numeric"
                placeholder="col"
                value={col}
                onChange={(e) => setCol(e.target.value)}
                aria-invalid={centerInvalid || undefined}
                className="bg-surface tabular"
              />
              <Button
                type="button"
                variant="outline"
                size="icon"
                title="Reset to frame centre"
                aria-label="Reset crop to frame centre"
                disabled={row === "" && col === ""}
                onClick={() => {
                  setRow("");
                  setCol("");
                }}
              >
                <RotateCcw aria-hidden />
              </Button>
            </div>
          </fieldset>
          <Button type="submit" disabled={!pair || running || centerInvalid} className="sm:col-span-2 lg:col-span-1">
            {running ? <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" /> : <Play aria-hidden />}
            {running ? "Interpolating" : "Interpolate"}
          </Button>
        </form>
        <div aria-live="polite" className="text-sm">
          {centerInvalid ? (
            <Unavailable className="border-t border-rule">Crop centre needs both row and column as whole numbers.</Unavailable>
          ) : null}
          {sensorNote ? (
            <p className="border-t border-rule px-4 py-2 text-xs text-ink-muted">
              Sensor list from params.yaml; the corpus index could not be read ({sensorNote}).
            </p>
          ) : null}
          {!framesLoading && frames?.error ? (
            <Unavailable className="border-t border-rule">Frame list unavailable: {frames.error}</Unavailable>
          ) : null}
          {!framesLoading && data && data.available === false ? (
            <Unavailable className="border-t border-rule">{data.reason ?? "No frame index for this sensor."}</Unavailable>
          ) : null}
          {!framesLoading && data && data.available !== false && !pairs.length ? (
            <Unavailable className="border-t border-rule">
              No local triplet candidates for {sensorLabel(sensor)}: T0 and T2 must both be present on disk.
            </Unavailable>
          ) : null}
        </div>
      </Panel>

      <div aria-live="polite" aria-busy={running} className="space-y-4">
        {runError ? (
          <Panel title="Interpolation failed" id="inf-error">
            <Unavailable>{runError}</Unavailable>
          </Panel>
        ) : null}
        {running && !result ? <ResultSkeleton /> : null}
        {running ? <p className="sr-only">Interpolating, please wait.</p> : null}
        {result ? <ResultView result={result} running={running} onPick={recenter} /> : null}
        {!result && !running && !runError && pair ? (
          <p className="border border-rule bg-surface px-4 py-3 text-sm text-ink-muted">
            Choose a pair and run Interpolate. The newest pair is selected by default.
          </p>
        ) : null}
      </div>
    </div>
  );
}

function parseCenter(row: string, col: string): [number, number] | null {
  if (row.trim() === "" || col.trim() === "") return null;
  const r = Number(row);
  const c = Number(col);
  if (!Number.isInteger(r) || !Number.isInteger(c) || r < 0 || c < 0) return null;
  return [r, c];
}

function ResultSkeleton() {
  return (
    <div className="grid grid-cols-2 gap-3 border border-rule bg-surface p-4 sm:grid-cols-3 xl:grid-cols-5">
      {Array.from({ length: 5 }, (_, i) => (
        <Skeleton key={i} className="aspect-square w-full rounded-none" />
      ))}
    </div>
  );
}

function ResultView({
  result,
  running,
  onPick,
}: {
  result: InterpolateIndexedResponse;
  running: boolean;
  onPick: (fx: number, fy: number) => void;
}) {
  const { crop } = result;
  const pred = result.stats?.t1_pred;

  return (
    <>
      <Panel
        title={`${sensorLabel(result.sensor)} · ${result.gap_min} min gap`}
        id="inf-result"
        actions={
          <span className="flex items-center gap-1.5 text-xs text-ink-muted">
            <Crosshair aria-hidden className="size-3.5" />
            Click a frame, or press Enter on a probed pixel, to re-centre the crop
          </span>
        }
      >
        <CompareViewport result={result} busy={running} onPick={onPick} />
      </Panel>

      <div className="grid gap-4 lg:grid-cols-[3fr_2fr]">
        <Panel title="Metrics against the observed midpoint" id="inf-metrics">
          <MetricsTable model={result.metrics.model} blend={result.metrics.blend} />
        </Panel>
        <Panel title="Run" id="inf-run">
          <dl className="divide-y divide-rule text-sm">
            <RunRow label="Model latency">{fmtNum(result.latency_ms, 1)} ms</RunRow>
            {result.total_ms != null ? <RunRow label="Request total">{fmtNum(result.total_ms, 1)} ms</RunRow> : null}
            <RunRow label="Backend">
              <span className="font-mono text-xs">{result.backend}</span>
            </RunRow>
            <RunRow label="Model version">
              <span className="font-mono text-xs">{result.model_version}</span>
            </RunRow>
            <RunRow label="Crop">
              {crop.size} px at ({crop.row}, {crop.col}) of {crop.frame_shape[0]} × {crop.frame_shape[1]}
            </RunRow>
            {pred ? (
              <RunRow label="T̂1 BT range">
                {fmtNum(pred.bt_min, 1)} to {fmtNum(pred.bt_max, 1)} K, mean {fmtNum(pred.bt_mean, 1)} K
              </RunRow>
            ) : null}
          </dl>
        </Panel>
      </div>
    </>
  );
}

function RunRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 px-4 py-2.5">
      <dt className="shrink-0 text-ink-muted">{label}</dt>
      <dd className="min-w-0 text-right break-words text-ink tabular">{children}</dd>
    </div>
  );
}
