/** Single place the API base URL is resolved, so no route hardcodes it. */
export const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

/** Fetch JSON from the API, raising ApiError so a route can render a real message
 *  rather than an empty state that hides the failure. */
export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { Accept: "application/json", ...init?.headers },
    cache: "no-store",
  });
  if (!res.ok) {
    throw new ApiError(`${init?.method ?? "GET"} ${path} returned ${res.status}`, res.status);
  }
  return res.json() as Promise<T>;
}

/** Like `api`, but a failure carries the server's `detail` (FastAPI 404/422 text), which
 *  names the fix ("no local frame at T2 ...") instead of a bare status code. */
export async function apiDetail<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { Accept: "application/json", ...init?.headers },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(`${init?.method ?? "GET"} ${path}: API unreachable at ${API_BASE}`, 0);
  }
  if (!res.ok) {
    let detail = "";
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
      else if (Array.isArray(body.detail))
        detail = body.detail
          .map((d: { msg?: string; loc?: unknown[] }) => `${(d.loc ?? []).slice(1).join(".")}: ${d.msg ?? ""}`)
          .join("; ");
    } catch {
      // Non-JSON error body; the status line is all there is.
    }
    throw new ApiError(
      `${init?.method ?? "GET"} ${path} returned ${res.status}${detail ? `: ${detail}` : ""}`,
      res.status,
    );
  }
  return res.json() as Promise<T>;
}

export type Health = {
  status: string;
  version: string;
  model_loaded: boolean;
  model_alias: string;
};

/** Fields every endpoint may carry when a data source is missing: HTTP 200 with
 *  `available: false` and a human reason, never fake numbers. */
export type Availability = {
  available: boolean;
  reason?: string;
};

/** Server-rendered thermal image. BT images span 180-330 K; the error map spans 0-15 K. */
export type ThermalImage = {
  png_b64: string;
  width: number;
  height: number;
  vmin_k: number;
  vmax_k: number;
};

export type Crop = {
  row: number;
  col: number;
  size: number;
  frame_shape: [number, number];
};

// GET /v1/corpus/coverage

export type CoverageGap = {
  after: string;
  before: string;
  minutes: number;
  missing: number;
};

export type CoveragePoint = {
  t: string;
  bt_mean_k: number | null;
  cloud_fraction_240k: number | null;
};

export type SensorCoverage = {
  sensor: string;
  cadence_min: number;
  frames: number;
  frames_local: number;
  first: string | null;
  last: string | null;
  span_hours: number | null;
  expected_frames: number | null;
  completeness: number | null;
  missing_frames: number | null;
  gaps: CoverageGap[];
  /** Keyed by gap duration in minutes, as a string ("20", "40", "60"). */
  triplets_by_gap: Record<string, number>;
  bt_mean_k: number | null;
  cloud_fraction_240k: number | null;
  nan_fraction: number | null;
  /** At most 400 points, downsampled evenly. */
  series: CoveragePoint[];
};

export type CorpusCoverage = Availability & {
  sensors: SensorCoverage[];
};

// GET /v1/frames/{sensor}

export type FrameEntry = { t: string; local: boolean };

export type FramePair = {
  t0: string;
  t2: string;
  gap_min: number;
  has_truth: boolean;
};

export type SensorFrames = Availability & {
  sensor: string;
  cadence_min: number;
  /** Newest last. */
  frames: FrameEntry[];
  /** Local triplet candidates, newest last. */
  pairs: FramePair[];
};

// POST /v1/interpolate/indexed

export type InterpolateIndexedRequest = {
  sensor: string;
  t0: string;
  gap_min: number;
  center: [number, number] | null;
  size: number;
  /** Also return 8-bit BT codes per frame, for client colormaps and pixel probes. */
  include_arrays?: boolean;
};

/** Row-major uint8 BT codes, base64. Code `nan_code` (0) is NaN / off-disk; codes 1..255
 *  map linearly to vmin_k..vmax_k: K = vmin + (code - 1) / 254 * (vmax - vmin). */
export type BtArray = {
  u8_b64: string;
  width: number;
  height: number;
  vmin_k: number;
  vmax_k: number;
  nan_code: number;
};

export type FrameMetrics = {
  l1_k: number;
  rmse_k: number;
  psnr: number;
  ssim: number;
  max_error_k?: number;
};

export type BtStats = {
  bt_min: number;
  bt_max: number;
  bt_mean: number;
  nan_fraction: number;
};

export type InterpolateIndexedResponse = {
  sensor: string;
  t0: string;
  t1: string;
  t2: string;
  gap_min: number;
  crop: Crop;
  images: {
    t0: ThermalImage;
    t1_pred: ThermalImage;
    t1_truth: ThermalImage | null;
    t2: ThermalImage;
    abs_error: ThermalImage | null;
  };
  /** Present only when the request set include_arrays; null or absent otherwise. */
  arrays?: {
    t0: BtArray;
    t1_pred: BtArray;
    t1_truth: BtArray | null;
    t2: BtArray;
  } | null;
  metrics: {
    model: FrameMetrics | null;
    blend: FrameMetrics | null;
  };
  stats: Record<string, BtStats>;
  /** Model time only; `total_ms` includes loading, cropping and rendering. */
  latency_ms: number;
  total_ms?: number;
  backend: string;
  model_version: string;
};

export function interpolateIndexed(
  body: InterpolateIndexedRequest,
): Promise<InterpolateIndexedResponse> {
  return apiDetail<InterpolateIndexedResponse>("/v1/interpolate/indexed", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

// GET /v1/timeline/{sensor}

export type TimelineFrame = {
  t: string;
  kind: "native" | "interpolated";
  image: ThermalImage;
};

export type SkippedPair = { t0: string; t2: string; reason: string };

export type Timeline = {
  sensor: string;
  cadence_min: number;
  densified_cadence_min: number;
  crop: Crop;
  frames: TimelineFrame[];
  skipped_pairs?: SkippedPair[];
  latency_ms: number;
  model_ms?: number;
  backend?: string;
  model_version?: string;
};

// POST /v1/drift/check and GET /v1/monitoring/status

export type DriftTest = {
  name: string;
  statistic: number | null;
  threshold: number;
  drifted: boolean;
};

export type DriftReference = {
  frames: number;
  bt_mean_k: number;
  bt_std_k: number;
  cloud_fraction_240k: number;
};

export type DriftCheck = Availability & {
  sensor: string;
  reference: DriftReference | null;
  current: {
    bt_mean_k: number;
    bt_std_k: number;
    cloud_fraction_240k: number;
    nan_fraction: number;
  } | null;
  tests: DriftTest[];
  drifted: boolean;
};

export type TrainingRunRef = { run_id: string; name: string; end_time: string };

export type RetrainDecision = {
  trigger: boolean;
  reason: string;
  new_frames: number;
  min_new_frames: number;
  last_training_run: TrainingRunRef | null;
  days_since_last_run: number | null;
};

export type SensorMonitoring = {
  sensor: string;
  requests: number;
  last_request: string | null;
  live: { bt_mean_k: number; cloud_fraction_240k: number } | null;
  reference: DriftReference | null;
  drifted: boolean;
  tests: DriftTest[];
  /** Why there is no reference (e.g. no index for the sensor). */
  reason?: string;
};

export type MonitoringStatus = Availability & {
  sensors: SensorMonitoring[];
  retrain: RetrainDecision | null;
};

// GET /v1/model/info

export type ModelServing = {
  backend: string;
  device: string;
  latency_baseline_ms: number | null;
  checkpoint: string | null;
};

export type RegistryEntry = {
  version: string;
  run_id: string;
  run_name: string | null;
  created: string | null;
  tags: Record<string, string>;
  params: Record<string, string>;
  metrics: Record<string, number>;
};

export type ModelVersion = {
  version: string;
  aliases: string[];
  run_id: string;
  run_name: string | null;
  created: string | null;
  status: string;
  test_ssim_mean: number | null;
  test_l1_k_mean: number | null;
};

export type ModelInfo = Availability & {
  name: string;
  alias: string;
  serving: ModelServing | null;
  registry: RegistryEntry | null;
  registry_reason?: string | null;
  versions: ModelVersion[] | null;
  lineage: Record<string, string> | null;
};

// GET /v1/evaluation/runs

/** Parsed from `test/{metric}_{sensor}_gap{g}`; a metric the run did not log is absent. */
export type EvalKey = {
  sensor: string;
  gap_min: number;
  ssim?: number | null;
  l1_k?: number | null;
  psnr?: number | null;
  rmse_k?: number | null;
  dice_240k?: number | null;
  blend_ssim?: number | null;
  blend_l1_k?: number | null;
};

export type EvalRun = {
  run_id: string;
  name: string;
  group: string | null;
  note: string | null;
  model: string | null;
  start_time: string | null;
  end_time?: string | null;
  train_sensors: string | null;
  best_epoch: string | null;
  /** Every `test/*_mean` metric the run logged, prefix stripped; absent when not logged. */
  test: {
    ssim_mean?: number | null;
    l1_k_mean?: number | null;
    psnr_mean?: number | null;
    dice_240k_mean?: number | null;
    [metric: string]: number | null | undefined;
  };
  per_key: EvalKey[];
};

export type EvaluationRuns = Availability & {
  experiment: string;
  runs: EvalRun[];
  baseline: EvalRun | null;
};

/** Human message for a failed request, so a route renders the cause rather than a blank. */
export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : "unreachable";
}
