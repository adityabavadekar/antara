"use client";

import { FileUp, Play, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { LabeledSelect } from "@/components/layout/labeled-select";
import { Status } from "@/components/layout/status";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  fmtBytes,
  inspectFrame,
  isMissingEndpoint,
  progressText,
  type FrameInspect,
  type Progress,
  type UploadRequest,
} from "@/lib/api-workspace";
import { errorMessage, type AppConfig } from "@/lib/api";
import { useConfig, useSensorLabel } from "@/components/config-provider";
import { fmtNum, fmtPct, fmtTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import { ProgressLine } from "@/features/inference/components/progress-line";

type SlotKey = "t0" | "t1" | "t2";

type SlotState =
  | { status: "checking"; file: File; progress: Progress | null }
  | { status: "ok"; file: File; info: FrameInspect }
  | { status: "invalid"; file: File | null; error: string }
  | { status: "error"; file: File; error: string }
  | { status: "needs-api"; file: File };

const SLOTS: { key: SlotKey; label: string; hint: string; required: boolean }[] = [
  { key: "t0", label: "T0, first frame", hint: "Required", required: true },
  { key: "t2", label: "T2, second frame", hint: "Required", required: true },
  { key: "t1", label: "T1, true midpoint", hint: "Optional: enables metrics, swipe and error map", required: false },
];

const NO_SENSOR = "__none__";

function validate(file: File, { formats, max_bytes }: AppConfig["upload"]): string | null {
  const name = file.name.toLowerCase();
  if (!formats.some((ext) => name.endsWith(ext))) {
    return `${file.name} is not a supported format. Use ${formats.join(", ")}.`;
  }
  if (file.size === 0) return `${file.name} is empty.`;
  if (file.size > max_bytes) {
    return `${file.name} is ${fmtBytes(file.size)}; the limit is ${fmtBytes(max_bytes)}. Crop or subsample it before uploading.`;
  }
  return null;
}

/** Nothing runs until T0 and T2 pass server inspection and agree in shape. */
export function UploadSource({
  running,
  initialSize,
  onRun,
}: {
  running: boolean;
  initialSize: number;
  onRun: (req: UploadRequest) => void;
}) {
  const sensorLabel = useSensorLabel();
  const cfg = useConfig();
  const { sensors, upload } = cfg;
  const [slots, setSlots] = useState<Partial<Record<SlotKey, SlotState>>>({});
  const [gap, setGap] = useState<string>("");
  const [sensor, setSensor] = useState<string>(NO_SENSOR);
  const [size, setSize] = useState<number>(initialSize);
  const [row, setRow] = useState("");
  const [col, setCol] = useState("");
  const aborts = useRef<Partial<Record<SlotKey, AbortController>>>({});

  useEffect(() => {
    const live = aborts.current;
    return () => Object.values(live).forEach((a) => a?.abort());
  }, []);

  function pick(key: SlotKey, file: File | null) {
    aborts.current[key]?.abort();
    if (!file) {
      setSlots((s) => ({ ...s, [key]: undefined }));
      return;
    }
    const bad = validate(file, upload);
    if (bad) {
      setSlots((s) => ({ ...s, [key]: { status: "invalid", file: null, error: bad } }));
      return;
    }
    const ctl = new AbortController();
    aborts.current[key] = ctl;
    setSlots((s) => ({ ...s, [key]: { status: "checking", file, progress: null } }));
    inspectFrame(file, {
      signal: ctl.signal,
      onUpload: (p) =>
        setSlots((s) => (s[key]?.file === file ? { ...s, [key]: { status: "checking", file, progress: p } } : s)),
    })
      .then((info) => {
        setSlots((s) => ({ ...s, [key]: { status: "ok", file, info } }));
        // Prefill from the file's own metadata, but never over what the operator typed.
        if (info.sensor_guess) setSensor((cur) => (cur === NO_SENSOR ? info.sensor_guess! : cur));
      })
      .catch((e) => {
        if (e instanceof DOMException && e.name === "AbortError") return;
        setSlots((s) => ({
          ...s,
          [key]: isMissingEndpoint(e) ? { status: "needs-api", file } : { status: "error", file, error: errorMessage(e) },
        }));
      });
  }

  const ok = (k: SlotKey) => {
    const s = slots[k];
    return s?.status === "ok" ? s.info : null;
  };
  const i0 = ok("t0");
  const i2 = ok("t2");
  const i1 = ok("t1");

  // Gap from timestamp guesses when both exist, else the operator's value, else the API default.
  const guessedGap =
    i0?.timestamp_guess && i2?.timestamp_guess
      ? Math.round((Date.parse(i2.timestamp_guess) - Date.parse(i0.timestamp_guess)) / 60000)
      : null;
  const gapValue = gap !== "" ? Number(gap) : (guessedGap && guessedGap > 0 ? guessedGap : upload.default_gap_min);
  const gapInvalid = !Number.isInteger(gapValue) || gapValue <= 0;

  const sameShape = (a: FrameInspect | null, b: FrameInspect | null) =>
    !a || !b || (a.shape[0] === b.shape[0] && a.shape[1] === b.shape[1]);
  const shapeMismatch = !sameShape(i0, i2) || !sameShape(i0, i1);

  const center = parseCenter(row, col);
  const centerInvalid = (row !== "" || col !== "") && center === null;

  const blockers: string[] = [];
  if (!i0) blockers.push("T0 required");
  if (!i2) blockers.push("T2 required");
  if (slots.t1 && slots.t1.status !== "ok") blockers.push("T1 not valid");
  if (Object.values(slots).some((s) => s?.status === "needs-api")) blockers.push("Needs API v2");
  if (shapeMismatch) blockers.push("Shapes differ");
  if (gapInvalid) blockers.push("Invalid gap");
  if (centerInvalid) blockers.push("Invalid crop centre");
  if (running) blockers.push("Run in progress");

  return (
    <form
      className="space-y-4 p-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (blockers.length || !i0 || !i2) return;
        onRun({
          t0: slots.t0!.file!,
          t2: slots.t2!.file!,
          t1: i1 ? slots.t1!.file : null,
          gap_min: gapValue,
          sensor: sensor === NO_SENSOR ? null : sensor,
          size,
          center,
        });
      }}
    >
      <p className="text-xs text-ink-muted">
        {upload.formats.join(", ")}, max {fmtBytes(upload.max_bytes)} each
      </p>
      {SLOTS.map((slot) => (
        <DropSlot key={slot.key} slot={slot} state={slots[slot.key]} onFile={(f) => pick(slot.key, f)} />
      ))}

      {shapeMismatch ? (
        <Status tone="bad" className="whitespace-normal">
          Shapes differ: T0 {i0?.shape.join(" × ")}, T2 {i2?.shape.join(" × ")}
          {i1 ? `, T1 ${i1.shape.join(" × ")}` : ""}
        </Status>
      ) : null}

      <div className="grid grid-cols-2 gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <label htmlFor="up-gap" className="text-xs text-ink-muted">
            Gap T0 to T2 (min)
          </label>
          <Input
            id="up-gap"
            inputMode="numeric"
            value={gap}
            placeholder={String(guessedGap && guessedGap > 0 ? guessedGap : upload.default_gap_min)}
            onChange={(e) => setGap(e.target.value)}
            aria-invalid={gapInvalid || undefined}
            aria-describedby="up-gap-hint"
            className="bg-surface tabular"
          />
          <span id="up-gap-hint" className="text-xs text-ink-muted">
            {gap === "" ? (guessedGap && guessedGap > 0 ? "From file timestamps" : `Default ${upload.default_gap_min}`) : "Set by you"}
          </span>
        </div>
        <LabeledSelect
          id="up-size"
          label="Crop size"
          value={String(size)}
          onValueChange={(v) => setSize(Number(v))}
          options={cfg.crop.sizes.map((s) => ({ value: String(s), label: `${s} px` }))}
        />
      </div>
      <LabeledSelect
        id="up-sensor"
        label="Sensor (optional, for telemetry)"
        value={sensor}
        onValueChange={setSensor}
        options={[
          { value: NO_SENSOR, label: "Not given" },
          ...sensors.map((s) => ({ value: s.id, label: sensorLabel(s.id) })),
        ]}
      />
      <fieldset className="flex min-w-0 flex-col gap-1">
        <legend className="mb-1 text-xs text-ink-muted">Crop centre (blank = sensor default region, else frame centre)</legend>
        <div className="flex gap-2">
          <label className="sr-only" htmlFor="up-row">Centre row</label>
          <Input id="up-row" inputMode="numeric" placeholder="row" value={row} onChange={(e) => setRow(e.target.value)} aria-invalid={centerInvalid || undefined} className="bg-surface tabular" />
          <label className="sr-only" htmlFor="up-col">Centre column</label>
          <Input id="up-col" inputMode="numeric" placeholder="col" value={col} onChange={(e) => setCol(e.target.value)} aria-invalid={centerInvalid || undefined} className="bg-surface tabular" />
        </div>
      </fieldset>

      <Button type="submit" className="w-full" disabled={blockers.length > 0} aria-describedby="up-blockers">
        <Play aria-hidden /> Interpolate upload
      </Button>
      {blockers.length ? (
        <ul id="up-blockers" aria-live="polite" className="space-y-1 text-xs text-ink-muted">
          {blockers.map((b) => (
            <li key={b}>{b}</li>
          ))}
        </ul>
      ) : null}
    </form>
  );
}

function DropSlot({
  slot,
  state,
  onFile,
}: {
  slot: (typeof SLOTS)[number];
  state: SlotState | undefined;
  onFile: (f: File | null) => void;
}) {
  const { formats } = useConfig().upload;
  const [over, setOver] = useState(false);
  const inputId = `up-file-${slot.key}`;
  const inputRef = useRef<HTMLInputElement>(null);

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        e.dataTransfer.dropEffect = "copy";
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        const f = e.dataTransfer.files[0];
        if (f) onFile(f);
      }}
      className={cn(
        "rounded-lg border border-dashed border-rule bg-page p-2.5",
        over && "border-solid border-primary bg-accent",
        state?.status === "invalid" || state?.status === "error" ? "border-error" : null,
      )}
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-sm font-medium text-ink">{slot.label}</span>
        <span className="text-xs text-ink-muted">{slot.hint}</span>
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <input
          ref={inputRef}
          id={inputId}
          type="file"
          accept={formats.join(",")}
          className="peer sr-only"
          aria-describedby={`${inputId}-status`}
          onChange={(e) => {
            onFile(e.target.files?.[0] ?? null);
            e.target.value = "";
          }}
        />
        <label
          htmlFor={inputId}
          className="inline-flex h-7 cursor-pointer items-center gap-1.5 rounded-md border bg-surface px-2.5 text-xs font-medium text-ink hover:bg-page peer-focus-visible:ring-2 peer-focus-visible:ring-ring motion-safe:transition-colors"
        >
          <FileUp aria-hidden className="size-3.5" />
          {state?.file ? "Replace file" : "Choose file"}
        </label>
        <span className="text-xs text-ink-muted">or drop it here</span>
        {state ? (
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            className="ml-auto"
            aria-label={`Remove ${slot.label}`}
            onClick={() => onFile(null)}
          >
            <X aria-hidden />
          </Button>
        ) : null}
      </div>
      <div id={`${inputId}-status`} aria-live="polite" className="mt-2 empty:mt-0">
        {state?.status === "checking" ? (
          <ProgressLine
            label={`${state.file.name}: ${
              state.progress && state.progress.total && state.progress.loaded >= state.progress.total
                ? "reading on the server"
                : progressText(state.progress, "uploading for inspection")
            }`}
            fraction={
              state.progress?.total && state.progress.loaded < state.progress.total
                ? state.progress.loaded / state.progress.total
                : null
            }
          />
        ) : null}
        {state?.status === "invalid" || state?.status === "error" ? (
          <Status tone="bad" className="whitespace-normal">
            {state.error}
          </Status>
        ) : null}
        {state?.status === "needs-api" ? (
          <Status tone="neutral" className="whitespace-normal">
            Needs API v2: POST /v1/frames/inspect
          </Status>
        ) : null}
        {state?.status === "ok" ? <InspectCard file={state.file} info={state.info} /> : null}
      </div>
    </div>
  );
}

function InspectCard({ file, info }: { file: File; info: FrameInspect }) {
  const sensorLabel = useSensorLabel();
  return (
    <div className="rounded-lg border bg-card">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-rule px-2 py-1.5">
        <span className="min-w-0 truncate font-mono text-xs text-ink" title={info.filename}>
          {info.filename}
        </span>
        {info.valid_bt_range ? (
          <Status tone="good">BT in valid range</Status>
        ) : (
          <Status tone="bad">BT outside valid range</Status>
        )}
      </div>
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-0.5 px-2 py-1.5 text-xs">
        <Fact k="Format">
          {info.format} · {fmtBytes(file.size)}
        </Fact>
        <Fact k="Shape">
          {info.shape.join(" × ")} {info.dtype}
        </Fact>
        {info.variable ? <Fact k="Variable">{info.variable}</Fact> : null}
        <Fact k="BT range">
          {fmtNum(info.bt_min, 1)} to {fmtNum(info.bt_max, 1)} K
        </Fact>
        <Fact k="BT mean">{fmtNum(info.bt_mean, 1)} K</Fact>
        <Fact k="NaN share">{fmtPct(info.nan_fraction)}</Fact>
        <Fact k="Sensor">{info.sensor_guess ? `${sensorLabel(info.sensor_guess)} (guessed)` : "Not recognised"}</Fact>
        <Fact k="Time">{info.timestamp_guess ? `${fmtTime(info.timestamp_guess)} (guessed)` : "Not found"}</Fact>
      </dl>
    </div>
  );
}

function Fact({ k, children }: { k: string; children: React.ReactNode }) {
  return (
    <>
      <dt className="text-ink-muted">{k}</dt>
      <dd className="min-w-0 break-words text-ink tabular">{children}</dd>
    </>
  );
}

export function parseCenter(row: string, col: string): [number, number] | null {
  if (row.trim() === "" || col.trim() === "") return null;
  const r = Number(row);
  const c = Number(col);
  if (!Number.isInteger(r) || !Number.isInteger(c) || r < 0 || c < 0) return null;
  return [r, c];
}
