"use client";

import { Crosshair, Database, Download, Play, RotateCcw, Upload } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { LabeledSelect } from "@/components/layout/labeled-select";
import { Panel, Unavailable } from "@/components/layout/panel";
import { Status } from "@/components/layout/status";
import { COLORMAPS, type ColormapName } from "@/components/thermal/colormap";
import { CompareViewport, VIEW_MODES, type ViewMode } from "@/components/thermal/compare-viewport";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { apiDetail, errorMessage, type FramePair, type SensorFrames } from "@/lib/api";
import {
  exportInterpolation,
  interpolateIndexedV2,
  interpolateUpload,
  isMissingEndpoint,
  progressText,
  type IndexedRequest,
  type InterpolateResult,
  type Progress,
  type UploadRequest,
} from "@/lib/api-workspace";
import { fmtInt, fmtNum, fmtTime, sensorLabel } from "@/lib/format";
import type { SensorOption } from "@/lib/sensors";
import { MetricsTable } from "@/features/inference/components/metrics-table";
import { ProgressLine } from "@/features/inference/components/progress-line";
import { RecentSessions } from "@/features/inference/components/recent-sessions";
import { UploadSource, parseCenter } from "@/features/inference/components/upload-source";
import { WorkspaceColumns } from "@/features/inference/components/workspace-columns";
import { addSession, type Session } from "@/features/inference/lib/sessions";
import { intParam, oneOf } from "@/features/inference/lib/params";
import { useUrlState } from "@/features/inference/lib/url-state";

const SIZES = [256, 384, 512] as const;
const CMAPS = COLORMAPS.map((c) => c.value);

type Source = "corpus" | "upload";
type FramesState = { sensor: string; data: SensorFrames | null; error: string | null };
type Phase =
  | { kind: "idle" }
  | { kind: "uploading"; progress: Progress | null; started: number }
  | { kind: "server"; started: number };
type Run = { id: number; result: InterpolateResult; request: IndexedRequest | null; upload: UploadRequest | null };
type Failure = { message: string; needsApi: string | null };
type ExportState =
  | { kind: "idle" }
  | { kind: "busy"; progress: Progress | null }
  | { kind: "done"; name: string }
  | { kind: "error"; message: string; needsApi: boolean };

const pairKey = (p: { t0: string; gap_min: number }) => `${p.t0}|${p.gap_min}`;

export function InferenceWorkbench({
  sensors,
  sensorNote,
  params,
}: {
  sensors: SensorOption[];
  sensorNote: string | null;
  params: Record<string, string>;
}) {
  const fallbackSensor =
    sensors.find((s) => s.id === "insat3ds" && (s.frames_local ?? 1) > 0)?.id ??
    sensors.find((s) => (s.frames_local ?? 1) > 0)?.id ??
    sensors[0]?.id ??
    "insat3ds";
  const urlCenter = params.center?.split(",") ?? [];

  const [source, setSource] = useState<Source>(oneOf(params.src, ["corpus", "upload"] as const) ?? "corpus");
  const [sensor, setSensor] = useState(sensors.some((s) => s.id === params.sensor) ? params.sensor : fallbackSensor);
  const [selected, setSelected] = useState<string | null>(
    params.t0 && intParam(params.gap) ? `${params.t0}|${intParam(params.gap)}` : null,
  );
  const [size, setSize] = useState<number>(intParam(params.size, SIZES) ?? 512);
  const [row, setRow] = useState(urlCenter.length === 2 ? urlCenter[0] : "");
  const [col, setCol] = useState(urlCenter.length === 2 ? urlCenter[1] : "");
  const [mode, setMode] = useState<ViewMode>(oneOf(params.mode, VIEW_MODES) ?? "side");
  const [cmap, setCmap] = useState<ColormapName>(oneOf(params.cmap, CMAPS) ?? "thermal");

  const [frames, setFrames] = useState<FramesState | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const [now, setNow] = useState(0);
  const runSeq = useRef(0);
  // A shared link names a pair: run it once, when the frame list confirms the pair exists.
  const autoReq = useRef<IndexedRequest | null>(
    source === "corpus" && params.t0 && intParam(params.gap)
      ? {
          sensor,
          t0: params.t0,
          gap_min: intParam(params.gap)!,
          center: parseCenter(row, col),
          size,
        }
      : null,
  );
  const runCorpusRef = useRef<(req: IndexedRequest) => Promise<void>>(async () => {});

  const running = phase.kind !== "idle";

  // Elapsed seconds while the server works: the honest progress for a single request.
  useEffect(() => {
    if (!running) return;
    const id = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(id);
  }, [running]);

  useEffect(() => {
    let live = true;
    apiDetail<SensorFrames>(`/v1/frames/${encodeURIComponent(sensor)}?limit=200`)
      .then((data) => {
        if (!live) return;
        setFrames({ sensor, data, error: null });
        const req = autoReq.current;
        if (req && req.sensor === sensor) {
          autoReq.current = null;
          if (data.pairs?.some((p) => p.t0 === req.t0 && p.gap_min === req.gap_min)) void runCorpusRef.current(req);
        }
      })
      .catch((e) => live && setFrames({ sensor, data: null, error: errorMessage(e) }));
    return () => {
      live = false;
    };
  }, [sensor]);

  const framesLoading = frames?.sensor !== sensor;
  const data = framesLoading ? null : frames?.data;
  const pairs = useMemo(() => [...(data?.pairs ?? [])].reverse(), [data]); // newest first
  const chosen = pairs.find((p) => pairKey(p) === selected) ?? null;
  const pair: FramePair | null = chosen ?? pairs[0] ?? null;
  const linkedMissing = !framesLoading && selected !== null && data && !chosen;

  const center = parseCenter(row, col);
  const centerInvalid = (row !== "" || col !== "") && center === null;

  useUrlState(
    source === "corpus"
      ? {
          src: null,
          sensor,
          t0: pair?.t0 ?? null,
          gap: pair?.gap_min ?? null,
          size,
          center: center ? center.join(",") : null,
          mode: mode === "side" ? null : mode,
          cmap: cmap === "thermal" ? null : cmap,
        }
      : { src: "upload", size, mode: mode === "side" ? null : mode, cmap: cmap === "thermal" ? null : cmap },
  );

  async function runCorpus(req: IndexedRequest) {
    const seq = ++runSeq.current;
    setPhase({ kind: "server", started: Date.now() });
    setNow(Date.now());
    setFailure(null);
    try {
      const result = await interpolateIndexedV2({ ...req, include_arrays: true });
      if (seq !== runSeq.current) return;
      setRun({ id: seq, result, request: req, upload: null });
      addSession({
        source: "corpus",
        sensor: req.sensor,
        t0: req.t0,
        gap: req.gap_min,
        size: req.size,
        center: req.center,
        mode,
        cmap,
        ssim: result.metrics.model?.ssim ?? null,
      });
    } catch (e) {
      if (seq === runSeq.current) setFailure({ message: errorMessage(e), needsApi: null });
    } finally {
      if (seq === runSeq.current) setPhase({ kind: "idle" });
    }
  }

  async function runUpload(req: UploadRequest) {
    const seq = ++runSeq.current;
    const started = Date.now();
    setPhase({ kind: "uploading", progress: null, started });
    setNow(started);
    setFailure(null);
    try {
      const result = await interpolateUpload(req, {
        onUpload: (p) => {
          if (seq !== runSeq.current) return;
          setPhase(p.total && p.loaded >= p.total ? { kind: "server", started: Date.now() } : { kind: "uploading", progress: p, started });
        },
      });
      if (seq !== runSeq.current) return;
      setRun({ id: seq, result, request: null, upload: req });
      addSession({
        source: "upload",
        sensor: req.sensor ?? null,
        t0: null,
        gap: req.gap_min,
        size: req.size,
        center: req.center,
        mode,
        cmap,
        ssim: result.metrics.model?.ssim ?? null,
        files: [req.t0.name, req.t2.name, ...(req.t1 ? [req.t1.name] : [])],
      });
    } catch (e) {
      if (seq !== runSeq.current) return;
      setFailure({
        message: errorMessage(e),
        needsApi: isMissingEndpoint(e) ? "POST /v1/interpolate/upload is not on this API" : null,
      });
    } finally {
      if (seq === runSeq.current) setPhase({ kind: "idle" });
    }
  }

  function submitCorpus(overrideCenter?: [number, number] | null) {
    if (!pair) return;
    void runCorpus({
      sensor,
      t0: pair.t0,
      gap_min: pair.gap_min,
      center: overrideCenter === undefined ? center : overrideCenter,
      size,
    });
  }

  useEffect(() => {
    runCorpusRef.current = runCorpus;
  });

  /** Clicking a frame (or Enter on a probed pixel) re-centres the crop there. `crop.row/col`
   *  is the window's top-left corner in full-frame pixels; fx/fy are fractions of the crop. */
  function recenter(fx: number, fy: number) {
    if (!run || running) return;
    const { row: r0, col: c0, size: s } = run.result.crop;
    const next: [number, number] = [Math.round(r0 + fy * s), Math.round(c0 + fx * s)];
    setRow(String(next[0]));
    setCol(String(next[1]));
    if (run.request) void runCorpus({ ...run.request, center: next });
    else if (run.upload) void runUpload({ ...run.upload, center: next });
  }

  function reload(s: Session) {
    if (s.source !== "corpus" || !s.sensor || !s.t0) return;
    setSource("corpus");
    setSensor(s.sensor);
    setSelected(`${s.t0}|${s.gap}`);
    setSize(s.size);
    setRow(s.center ? String(s.center[0]) : "");
    setCol(s.center ? String(s.center[1]) : "");
    setMode(s.mode);
    setCmap(s.cmap);
    void runCorpus({ sensor: s.sensor, t0: s.t0, gap_min: s.gap, center: s.center, size: s.size });
  }

  const elapsed = phase.kind !== "idle" ? Math.max(0, Math.round((now - phase.started) / 1000)) : 0;
  const progress =
    phase.kind === "uploading" ? (
      <ProgressLine
        label={progressText(phase.progress, "Uploading frames")}
        fraction={phase.progress?.total ? phase.progress.loaded / phase.progress.total : null}
      />
    ) : phase.kind === "server" ? (
      <ProgressLine label={`Interpolating on the server, ${elapsed} s elapsed`} fraction={null} />
    ) : null;

  const sensorOptions = sensors.map((s) => ({
    value: s.id,
    label: s.frames_local === null ? sensorLabel(s.id) : `${sensorLabel(s.id)} · ${fmtInt(s.frames_local)} local`,
  }));
  const pairOptions = pairs.map((p) => ({
    value: pairKey(p),
    label: `${fmtTime(p.t0)} +${p.gap_min} min${p.has_truth ? " · truth" : ""}`,
  }));

  const corpusBlocker = !pair
    ? framesLoading
      ? "Loading the frame list"
      : "No local pair for this sensor"
    : centerInvalid
      ? "Crop centre needs both row and column as whole numbers"
      : running
        ? "A run is in progress"
        : null;

  const controls = (
    <Tabs value={source} onValueChange={(v) => setSource(v as Source)} className="gap-0">
      <TabsList aria-label="Frame source" className="m-3 mb-0 grid h-auto w-auto grid-cols-2 rounded-none">
        <TabsTrigger value="corpus" className="rounded-none">
          <Database aria-hidden /> From corpus
        </TabsTrigger>
        <TabsTrigger value="upload" className="rounded-none">
          <Upload aria-hidden /> Upload
        </TabsTrigger>
      </TabsList>

      <TabsContent value="corpus" forceMount className="data-[state=inactive]:hidden">
        <form
          className="space-y-3 p-3"
          onSubmit={(e) => {
            e.preventDefault();
            submitCorpus();
          }}
        >
          <LabeledSelect
            id="inf-sensor"
            label="Sensor"
            value={sensor}
            onValueChange={(v) => {
              setSensor(v);
              setSelected(null);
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
              <label className="sr-only" htmlFor="inf-row">Centre row</label>
              <Input id="inf-row" inputMode="numeric" placeholder="row" value={row} onChange={(e) => setRow(e.target.value)} aria-invalid={centerInvalid || undefined} className="bg-surface tabular" />
              <label className="sr-only" htmlFor="inf-col">Centre column</label>
              <Input id="inf-col" inputMode="numeric" placeholder="col" value={col} onChange={(e) => setCol(e.target.value)} aria-invalid={centerInvalid || undefined} className="bg-surface tabular" />
              <Button
                type="button"
                variant="outline"
                size="icon"
                title={row === "" && col === "" ? "Already at the frame centre" : "Reset to frame centre"}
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
          <Button type="submit" className="w-full" disabled={corpusBlocker !== null} aria-describedby="inf-blocker">
            <Play aria-hidden /> Interpolate
          </Button>
          <div id="inf-blocker" aria-live="polite" className="space-y-2 text-xs text-ink-muted">
            {corpusBlocker ? <p>Disabled: {corpusBlocker}.</p> : null}
            {linkedMissing ? (
              <Status tone="bad" className="whitespace-normal">
                The linked pair is not in the local frame list; the newest pair is selected instead.
              </Status>
            ) : null}
            {sensorNote ? <p>Sensor list from params.yaml; the corpus index could not be read ({sensorNote}).</p> : null}
            {!framesLoading && frames?.error ? (
              <Status tone="bad" className="whitespace-normal">
                Frame list unavailable: {frames.error}
              </Status>
            ) : null}
            {!framesLoading && data && data.available === false ? (
              <Status tone="bad" className="whitespace-normal">{data.reason ?? "No frame index for this sensor."}</Status>
            ) : null}
            {!framesLoading && data && data.available !== false && !pairs.length ? (
              <p>
                No local triplet candidates for {sensorLabel(sensor)}: T0 and T2 must both be on disk. Pick another
                sensor, run the ingest DAG, or use Upload.
              </p>
            ) : null}
          </div>
        </form>
      </TabsContent>

      <TabsContent value="upload" forceMount className="data-[state=inactive]:hidden">
        <UploadSource sensors={sensors} running={running} initialSize={size} onRun={(r) => void runUpload(r)} />
      </TabsContent>

      <RecentSessions onReload={reload} disabled={running} />
    </Tabs>
  );

  const result = run?.result ?? null;

  return (
    <WorkspaceColumns
      id="inf"
      left={{ title: "Controls", content: controls }}
      right={{
        title: "Measurements",
        content: result ? (
          <Measurements key={run!.id} run={run!} />
        ) : (
          <p className="px-3 py-3 text-sm text-ink-muted">
            No measurements yet. Run an interpolation from the controls; scores against the observed midpoint,
            latency and the served model version appear here.
          </p>
        ),
      }}
    >
      <div aria-live="polite" aria-busy={running} className="space-y-4">
        {running ? <p className="sr-only">Interpolating, please wait.</p> : null}
        {failure ? (
          <Panel title="Interpolation failed" id="inf-error">
            {failure.needsApi ? (
              <Unavailable>Needs API update: {failure.needsApi}. Upload works once the backend serves API v2.</Unavailable>
            ) : (
              <Unavailable>{failure.message}</Unavailable>
            )}
          </Panel>
        ) : null}
        {running && !result ? (
          <div className="space-y-3 border border-rule bg-surface p-4">
            {progress}
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              {Array.from({ length: 6 }, (_, i) => (
                <Skeleton key={i} className="aspect-square w-full rounded-none" />
              ))}
            </div>
          </div>
        ) : null}
      </div>

      {result ? (
        <Panel
          title={
            result.sensor
              ? `${sensorLabel(result.sensor)} · ${result.gap_min} min gap`
              : `Uploaded frames · ${result.gap_min} min gap`
          }
          id="inf-result"
          actions={
            <span className="flex items-center gap-1.5 text-xs text-ink-muted">
              <Crosshair aria-hidden className="size-3.5" />
              {fmtTime(result.t0)} → {fmtTime(result.t2)}
            </span>
          }
        >
          {running ? <div className="border-b border-rule px-4 py-2">{progress}</div> : null}
          <CompareViewport
            result={result}
            busy={running}
            onPick={recenter}
            mode={mode}
            onModeChange={setMode}
            colormap={cmap}
            onColormapChange={setCmap}
          />
        </Panel>
      ) : null}

      {!result && !running && !failure ? (
        <Panel title="Viewer" id="inf-empty">
          <p className="px-4 py-6 text-sm text-ink-muted">
            Nothing to show yet. {source === "corpus"
              ? framesLoading
                ? "Loading this sensor's local frames..."
                : pair
                  ? "Choose a pair on the left and press Interpolate; the newest pair is selected."
                  : "This sensor has no local pair; choose another sensor or switch to Upload."
              : "Add T0 and T2 on the left; once both pass inspection, press Interpolate upload."}
          </p>
        </Panel>
      ) : null}
    </WorkspaceColumns>
  );
}

function Measurements({ run }: { run: Run }) {
  const { result, request } = run;
  const pred = result.stats?.t1_pred;
  const { crop } = result;
  const [exp, setExp] = useState<ExportState>({ kind: "idle" });

  async function doExport() {
    if (!request) return;
    setExp({ kind: "busy", progress: null });
    try {
      const name = await exportInterpolation(request, (p) => setExp({ kind: "busy", progress: p }));
      setExp({ kind: "done", name });
    } catch (e) {
      setExp({ kind: "error", message: errorMessage(e), needsApi: isMissingEndpoint(e) });
    }
  }

  const exportBlocker = !request
    ? "Export covers corpus runs; uploaded frames are not kept on the server"
    : exp.kind === "error" && exp.needsApi
      ? "Needs API update: POST /v1/interpolate/export is not on this API"
      : exp.kind === "busy"
        ? "Export in progress"
        : null;

  return (
    <div className="divide-y divide-rule">
      <section aria-labelledby="inf-m-metrics">
        <h3 id="inf-m-metrics" className="px-3 pt-3 pb-1 text-xs font-semibold text-ink uppercase">
          Against the observed midpoint
        </h3>
        <MetricsTable model={result.metrics.model} blend={result.metrics.blend} />
      </section>

      <section aria-labelledby="inf-m-run">
        <h3 id="inf-m-run" className="px-3 pt-3 pb-1 text-xs font-semibold text-ink uppercase">
          Run
        </h3>
        <dl className="divide-y divide-rule text-sm">
          <RunRow label="Model latency">{fmtNum(result.latency_ms, 1)} ms</RunRow>
          {result.total_ms != null ? <RunRow label="Request total">{fmtNum(result.total_ms, 1)} ms</RunRow> : null}
          <RunRow label="Served model">
            <span className="font-mono text-xs">{result.model_version}</span>
          </RunRow>
          <RunRow label="Backend">
            <span className="font-mono text-xs">{result.backend}</span>
          </RunRow>
          <RunRow label="Source">{result.source === "upload" || !request ? "Upload" : "Corpus"}</RunRow>
          <RunRow label="Crop">
            {crop.size} px at ({crop.row}, {crop.col}) of {crop.frame_shape[0]} × {crop.frame_shape[1]}
          </RunRow>
          {pred ? (
            <RunRow label="T̂1 BT">
              {fmtNum(pred.bt_min, 1)} to {fmtNum(pred.bt_max, 1)} K, mean {fmtNum(pred.bt_mean, 1)}
            </RunRow>
          ) : null}
        </dl>
      </section>

      <section aria-labelledby="inf-m-export" className="space-y-2 p-3">
        <h3 id="inf-m-export" className="text-xs font-semibold text-ink uppercase">
          Export
        </h3>
        <Button
          type="button"
          variant="outline"
          className="w-full"
          disabled={exportBlocker !== null}
          aria-describedby="inf-export-status"
          onClick={() => void doExport()}
        >
          <Download aria-hidden /> Download result as .nc
        </Button>
        <div id="inf-export-status" aria-live="polite" className="text-xs text-ink-muted">
          {exp.kind === "busy" ? (
            <ProgressLine
              label={exp.progress ? progressText(exp.progress, "Downloading") : "Server is writing the NetCDF file"}
              fraction={exp.progress?.total ? exp.progress.loaded / exp.progress.total : null}
            />
          ) : exportBlocker ? (
            <p>Disabled: {exportBlocker}.</p>
          ) : exp.kind === "done" ? (
            <Status tone="good">Saved {exp.name}</Status>
          ) : exp.kind === "error" ? (
            <Status tone="bad" className="whitespace-normal">{exp.message}</Status>
          ) : (
            <p>T0, T̂1, T1 (when observed) and T2 on the crop grid, with CF attributes and the model version.</p>
          )}
        </div>
      </section>
    </div>
  );
}

function RunRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3 px-3 py-2">
      <dt className="shrink-0 text-ink-muted">{label}</dt>
      <dd className="min-w-0 text-right break-words text-ink tabular">{children}</dd>
    </div>
  );
}
