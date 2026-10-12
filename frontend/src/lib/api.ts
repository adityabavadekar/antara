/** Single place the API base URL is resolved, so no route hardcodes it. */
export const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";

let browserToken: Promise<string | null> | null = null;

/** Server: the session cookie. Browser: the same token, fetched once from the same-origin route. */
async function bearer(): Promise<Record<string, string>> {
  let token: string | null = null;
  if (typeof window === "undefined") {
    const { cookies } = await import("next/headers");
    const { SESSION_COOKIE } = await import("@/lib/session");
    token = (await cookies()).get(SESSION_COOKIE)?.value ?? null;
  } else {
    browserToken ??= fetch("/api/auth/token", { cache: "no-store" })
      .then((r) => (r.ok ? (r.json() as Promise<{ token: string }>) : null))
      .then((b) => b?.token ?? null)
      .catch(() => null);
    token = await browserToken;
  }
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function authHeaders(extra?: HeadersInit): Promise<Record<string, string>> {
  return { Accept: "application/json", ...(await bearer()), ...(extra as Record<string, string> | undefined) };
}

/** A 401 means the session ended (expired, revoked or disabled): back to the sign-in page. */
export async function signInAgain(): Promise<never> {
  const next = typeof window === "undefined" ? "" : `?next=${encodeURIComponent(location.pathname + location.search)}`;
  if (typeof window === "undefined") {
    const { redirect } = await import("next/navigation");
    redirect("/login?expired=1");
  }
  browserToken = null;
  if (location.pathname !== "/login") location.assign(`/login${next}${next ? "&" : "?"}expired=1`);
  return new Promise<never>(() => {});
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

/** Throws ApiError so a route renders a real message, not an empty state. */
export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: await authHeaders(init?.headers),
    cache: "no-store",
  });
  if (res.status === 401) await signInAgain();
  if (!res.ok) {
    throw new ApiError(`${init?.method ?? "GET"} ${path} returned ${res.status}`, res.status);
  }
  return res.json() as Promise<T>;
}

/** Like `api`, but the error carries the server's FastAPI `detail`. */
export async function apiDetail<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: await authHeaders(init?.headers),
      cache: "no-store",
    });
  } catch {
    throw new ApiError(`${init?.method ?? "GET"} ${path}: API unreachable at ${API_BASE}`, 0);
  }
  if (res.status === 401) await signInAgain();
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
  /** Added after v1; absent on an older API. */
  model_version?: string | null;
  backend?: string | null;
  device?: string | null;
  latency_baseline_ms?: number | null;
};

/** HTTP 200 with `available: false` and a human reason when a data source is missing. */
export type Availability = {
  available: boolean;
  reason?: string;
};

/** Server-rendered thermal image; the range it spans is in vmin_k / vmax_k. */
export type ThermalImage = {
  png_b64: string;
  width: number;
  height: number;
  vmin_k: number;
  vmax_k: number;
};

// GET /v1/config

export type Rgb = [number, number, number];
export type ColorStops = [number, Rgb][];

export type SensorInfo = {
  id: string;
  label: string;
  band: string | null;
  cadence_min: number;
  gaps_min: number[];
  local_frames: number;
  sub_lon_deg?: number | null;
  default_region?: { lat: number; lon: number; label: string } | null;
  regions?: { id: string; label: string; lat: number; lon: number }[];
  dataset_url?: string | null;
  attribution?: string | null;
};

export type BtClass = { below_k: number | null; label: string };
export type LegendZone = { from_k: number; to_k: number; label: string };

export type MetricSpec = {
  key: string;
  label: string;
  unit: string;
  digits: number;
  higher_is_better: boolean;
};

export type AppConfig = {
  sensors: SensorInfo[];
  bt_display_k: [number, number];
  bt_valid_k: [number, number];
  error_display_k: [number, number];
  cloud_threshold_k: number;
  bt_classes: BtClass[];
  legend_ticks_k: number[];
  legend_zones_k: LegendZone[];
  crop: {
    sizes: number[];
    default: number;
    timeline_default: number;
    timeline_max_frames?: number;
    min: number;
    max: number;
  };
  upload: { max_bytes: number; formats: string[]; default_gap_min: number };
  colormaps: { thermal: { stops: ColorStops }; error: { stops: ColorStops } };
  metrics: MetricSpec[];
};

/** Null when the API has no /v1/config (older API) or is unreachable. */
export async function fetchConfig(): Promise<AppConfig | null> {
  try {
    const res = await fetch(`${API_BASE}/v1/config`, {
      headers: { Accept: "application/json" },
      next: { revalidate: 300 },
      signal: AbortSignal.timeout(5_000),
    });
    return res.ok ? ((await res.json()) as AppConfig) : null;
  } catch {
    return null;
  }
}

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

/** uint8 BT codes, base64; 0 is NaN, else K = vmin + (code - 1) / 254 * (vmax - vmin). */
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
  /** 8-bit BT for the probe; absent on an older API. */
  array?: BtArray | null;
  /** The file behind a native frame, or the pair a synthesized one was made from. */
  source?: {
    kind: string;
    granule?: string | null;
    file?: string | null;
    path?: string | null;
    dataset?: string | null;
    sha256?: string | null;
    calibration?: string | null;
    band?: string | null;
    from?: [string, string];
    files?: [string, string];
  } | null;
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
  geo?: import("@/lib/geo").CropGeo | null;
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
  /** Frame-to-frame spread of the per-frame means, the z-test denominator. */
  bt_mean_spread_k?: number | null;
  cloud_fraction_spread?: number | null;
  /** INSAT: off-disk space pixels excluded from the statistics. */
  space_masked?: boolean;
  offdisk_fraction?: number;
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
  /** API contract v2; absent on an older API. */
  card?: ModelCard | null;
  /** Promotion gate for the challenger alias; null without one. */
  gate?: {
    metric: string;
    challenger_version: string;
    champion_version: string;
    passed: boolean;
    mean: { challenger: number | null; champion: number | null; gain: number | null };
    regressions: { sensor: string; gap_min: number | null; gain?: number | null; reason: string }[];
  } | null;
  mlflow_run_url?: string | null;
  mlflow_model_url?: string | null;
};

export type Attribution = Availability & {
  target?: string;
  crops?: number;
  surrogate?: string;
  surrogate_r2_cv?: number;
  importance?: { feature: string; label: string; mean_abs_shap: number; direction: number }[];
  worst_cases?: {
    sensor: string;
    gap_min: number;
    ssim?: number;
    predicted: number;
    reasons: { rule: string; weight: number }[];
  }[];
  run_name?: string;
  model_version?: string | null;
  mlflow_run_url?: string | null;
};

export type Insight = {
  id: string;
  title: string;
  text: string;
  tone: "good" | "warn" | "info";
};

export type Insights = { model: Insight[]; corpus: Insight[]; model_version: string | null; run_name: string | null };

/** Failure modes are API-derived statements, never written here. */
export type ModelCard = {
  intended_use?: string | null;
  out_of_scope?: string[] | null;
  data_composition?: {
    sensor: string;
    frames: number | null;
    train_window: string | null;
    test_window: string | null;
  }[] | null;
  known_failure_modes?: string[] | null;
  promotion_floor?: {
    metric: string;
    min_value: number | null;
    require_no_sensor_regression?: boolean;
    require_approval_tag?: boolean;
  } | null;
  per_sensor?: {
    sensor: string;
    gap_min: number;
    ssim: number | null;
    l1_k: number | null;
    blend_ssim: number | null;
    blend_l1_k: number | null;
  }[] | null;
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

// API contract v2: GET /v1/links, /v1/monitoring/health, /v1/activity

export type Links = {
  mlflow: string | null;
  grafana: string | null;
  repo: string | null;
  api_docs: string | null;
};

export type MonitoringHealth = Availability & {
  window?: string;
  request_rate_rps?: number | null;
  /** 5xx share of requests, 0..1. */
  error_rate?: number | null;
  latency_p50_ms?: number | null;
  latency_p99_ms?: number | null;
  inference_p95_ms?: number | null;
  served_model_version?: string | null;
  uptime_s?: number | null;
  grafana_url?: string | null;
};

export type ActivityItem = {
  t: string | null;
  kind: "run" | "model_version" | "alias" | string;
  title: string;
  detail?: string | null;
  status: "ok" | "failed" | "running" | "info" | string;
  link?: string | null;
};

export type Activity = Availability & { items: ActivityItem[] };

/** `missing` means a 404 route: a version gap, not an outage. */
export type Probe<T> =
  | { state: "ok"; data: T }
  | { state: "missing"; message: string }
  | { state: "error"; message: string };

/** Fetch JSON without throwing; works in server and client components. */
export async function probe<T>(path: string, init?: RequestInit & { timeoutMs?: number }): Promise<Probe<T>> {
  const { timeoutMs = 10_000, ...rest } = init ?? {};
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeoutMs);
  const outer = rest.signal;
  if (outer) outer.addEventListener("abort", () => ctl.abort(), { once: true });
  const headers = await authHeaders(rest.headers);
  let unauthorized = false;
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      ...rest,
      signal: ctl.signal,
      headers,
      cache: "no-store",
    });
    if (res.status === 401) {
      unauthorized = true;
      return { state: "error", message: "Signed out" };
    }
    if (res.status === 404 || res.status === 405) {
      return { state: "missing", message: `GET ${path} returned ${res.status}` };
    }
    if (!res.ok) return { state: "error", message: `GET ${path} returned ${res.status}` };
    return { state: "ok", data: (await res.json()) as T };
  } catch (e) {
    const aborted = e instanceof DOMException && e.name === "AbortError";
    return {
      state: "error",
      message: aborted ? `GET ${path} timed out after ${timeoutMs / 1000} s` : `API unreachable at ${API_BASE}`,
    };
  } finally {
    clearTimeout(timer);
    // Outside the try: redirect() works by throwing, which the catch above would swallow.
    if (unauthorized) await signInAgain();
  }
}

/** MLflow UI deep links. `#/runs/<id>` redirects to the run inside its experiment. */
export function mlflowRunLink(base: string | null | undefined, runId: string | null | undefined): string | null {
  if (!base || !runId) return null;
  return `${base.replace(/\/$/, "")}/#/runs/${encodeURIComponent(runId)}`;
}

export function mlflowModelVersionLink(
  base: string | null | undefined,
  name: string | null | undefined,
  version: string | null | undefined,
): string | null {
  if (!base || !name || !version) return null;
  return `${base.replace(/\/$/, "")}/#/models/${encodeURIComponent(name)}/versions/${encodeURIComponent(version)}`;
}

/** Absolute URL for an API-relative path such as `/docs`. */
export function apiUrl(path: string): string {
  return /^https?:/.test(path) ? path : `${API_BASE}${path}`;
}

/** Human message for a failed request, so a route renders the cause rather than a blank. */
export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : "unreachable";
}
