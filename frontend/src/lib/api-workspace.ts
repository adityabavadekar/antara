/** Types and transport for the Inference and Timeline workspaces (API contract v2 additions).
 *  Uploads go through XMLHttpRequest because `fetch` cannot report upload progress; downloads
 *  stream through `fetch` so progress is real when the server sends a Content-Length. */

import {
  API_BASE,
  ApiError,
  apiDetail,
  type BtArray,
  type Crop,
  type FrameMetrics,
  type ThermalImage,
} from "@/lib/api";

export const MAX_UPLOAD_BYTES = 64 * 1024 * 1024;
export const UPLOAD_EXTENSIONS = [".nc", ".h5", ".hdf5", ".npz", ".npy"] as const;

// POST /v1/frames/inspect

export type FrameInspect = {
  filename: string;
  format: string;
  shape: [number, number];
  dtype: string;
  variable: string | null;
  bt_min: number | null;
  bt_max: number | null;
  bt_mean: number | null;
  nan_fraction: number | null;
  timestamp_guess: string | null;
  sensor_guess: string | null;
  valid_bt_range: boolean;
};

// Richer metrics (v2). Every v2 field is optional so an older API still type-checks and the
// table can say which values need the API update.

export type MetricsV2 = FrameMetrics & {
  mae_k?: number | null;
  mse_k2?: number | null;
  dice_240k?: number | null;
  centroid_shift_px?: number | null;
};

export type InterpolateResult = {
  sensor: string | null;
  t0: string | null;
  t1: string | null;
  t2: string | null;
  gap_min: number;
  crop: Crop;
  images: {
    t0: ThermalImage;
    t1_pred: ThermalImage;
    t1_truth: ThermalImage | null;
    t2: ThermalImage;
    abs_error: ThermalImage | null;
    /** v2: per-pixel SSIM of prediction against truth, 0..1, low SSIM bright. */
    ssim_map?: ThermalImage | null;
  };
  arrays?: {
    t0: BtArray;
    t1_pred: BtArray;
    t1_truth: BtArray | null;
    t2: BtArray;
  } | null;
  metrics: { model: MetricsV2 | null; blend: MetricsV2 | null };
  stats: Record<string, { bt_min: number; bt_max: number; bt_mean: number; nan_fraction: number }>;
  latency_ms: number;
  total_ms?: number;
  backend: string;
  model_version: string;
  source?: "upload" | "indexed";
};

export type IndexedRequest = {
  sensor: string;
  t0: string;
  gap_min: number;
  center: [number, number] | null;
  size: number;
  include_arrays?: boolean;
};

export function interpolateIndexedV2(body: IndexedRequest): Promise<InterpolateResult> {
  return apiDetail<InterpolateResult>("/v1/interpolate/indexed", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

/** FastAPI answers an unknown route with 404 `{"detail": "Not Found"}` (or 405 for a method it
 *  lacks), which is how an older API without a v2 endpoint shows up. A 404 about a sensor or
 *  timestamp carries its own detail text and is a real error, not a missing endpoint. */
export function isMissingEndpoint(e: unknown): boolean {
  if (!(e instanceof ApiError)) return false;
  if (e.status === 405) return true;
  return e.status === 404 && /returned 404(: Not Found)?$/.test(e.message);
}

export type Progress = { loaded: number; total: number | null };

function parseDetail(text: string): string {
  try {
    const body = JSON.parse(text) as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail))
      return body.detail
        .map((d: { msg?: string; loc?: unknown[] }) => `${(d.loc ?? []).slice(1).join(".")}: ${d.msg ?? ""}`)
        .join("; ");
  } catch {
    // Not JSON; the status line is all there is.
  }
  return "";
}

/** Multipart POST with upload progress. Resolves with parsed JSON, rejects with ApiError
 *  carrying the server's detail. `signal` aborts the request. */
export function postMultipart<T>(
  path: string,
  form: FormData,
  opts: { onUpload?: (p: Progress) => void; signal?: AbortSignal } = {},
): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}${path}`);
    xhr.setRequestHeader("Accept", "application/json");
    xhr.upload.onprogress = (e) =>
      opts.onUpload?.({ loaded: e.loaded, total: e.lengthComputable ? e.total : null });
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as T);
        } catch {
          reject(new ApiError(`POST ${path} returned malformed JSON`, xhr.status));
        }
        return;
      }
      const detail = parseDetail(xhr.responseText);
      reject(new ApiError(`POST ${path} returned ${xhr.status}${detail ? `: ${detail}` : ""}`, xhr.status));
    };
    xhr.onerror = () => reject(new ApiError(`POST ${path}: API unreachable at ${API_BASE}`, 0));
    xhr.onabort = () => reject(new DOMException("Aborted", "AbortError"));
    opts.signal?.addEventListener("abort", () => xhr.abort(), { once: true });
    xhr.send(form);
  });
}

export function inspectFrame(file: File, opts: { onUpload?: (p: Progress) => void; signal?: AbortSignal } = {}) {
  const form = new FormData();
  form.append("file", file);
  return postMultipart<FrameInspect>("/v1/frames/inspect", form, opts);
}

export type UploadRequest = {
  t0: File;
  t2: File;
  t1?: File | null;
  gap_min: number;
  sensor?: string | null;
  size: number;
  center: [number, number] | null;
};

export function interpolateUpload(
  req: UploadRequest,
  opts: { onUpload?: (p: Progress) => void; signal?: AbortSignal } = {},
) {
  const form = new FormData();
  form.append("t0", req.t0);
  form.append("t2", req.t2);
  if (req.t1) form.append("t1", req.t1);
  form.append("gap_min", String(req.gap_min));
  if (req.sensor) form.append("sensor", req.sensor);
  form.append("size", String(req.size));
  if (req.center) form.append("center", `${req.center[0]},${req.center[1]}`);
  form.append("include_arrays", "true");
  return postMultipart<InterpolateResult>("/v1/interpolate/upload", form, opts);
}

/** Streams a file download so progress is real, then hands the browser the blob. */
export async function downloadFile(
  path: string,
  init: RequestInit,
  fallbackName: string,
  onProgress?: (p: Progress) => void,
): Promise<string> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { ...init, cache: "no-store" });
  } catch {
    throw new ApiError(`${init.method ?? "GET"} ${path}: API unreachable at ${API_BASE}`, 0);
  }
  if (!res.ok) {
    const detail = parseDetail(await res.text().catch(() => ""));
    throw new ApiError(`${init.method ?? "GET"} ${path} returned ${res.status}${detail ? `: ${detail}` : ""}`, res.status);
  }
  const lenHeader = res.headers.get("Content-Length");
  const total = lenHeader ? Number(lenHeader) : null;
  const chunks: BlobPart[] = [];
  let loaded = 0;
  if (res.body) {
    const reader = res.body.getReader();
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      chunks.push(value);
      loaded += value.byteLength;
      onProgress?.({ loaded, total });
    }
  } else {
    chunks.push(await res.arrayBuffer());
  }
  const blob = new Blob(chunks, { type: res.headers.get("Content-Type") ?? "application/octet-stream" });
  const name = filenameFrom(res.headers.get("Content-Disposition")) ?? fallbackName;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  return name;
}

function filenameFrom(disposition: string | null): string | null {
  if (!disposition) return null;
  const star = /filename\*=(?:UTF-8'')?([^;]+)/i.exec(disposition);
  if (star) return decodeURIComponent(star[1].trim().replace(/"/g, ""));
  const plain = /filename="?([^";]+)"?/i.exec(disposition);
  return plain ? plain[1].trim() : null;
}

export function exportInterpolation(req: IndexedRequest, onProgress?: (p: Progress) => void) {
  return downloadFile(
    "/v1/interpolate/export",
    {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/x-netcdf" },
      body: JSON.stringify({ ...req, include_arrays: false }),
    },
    `antara_${req.sensor}_${req.t0.replace(/[:]/g, "")}.nc`,
    onProgress,
  );
}

export type TimelineQuery = {
  sensor: string;
  start: string | null;
  count: number;
  size: number;
};

export function exportTimeline(q: TimelineQuery, format: "gif" | "nc", onProgress?: (p: Progress) => void) {
  const params = new URLSearchParams({ format, count: String(q.count), size: String(q.size) });
  if (q.start) params.set("start", q.start);
  return downloadFile(
    `/v1/timeline/${encodeURIComponent(q.sensor)}/export?${params}`,
    { method: "GET" },
    `antara_${q.sensor}_timeline.${format}`,
    onProgress,
  );
}

export function fmtBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function progressText(p: Progress | null, verb: string): string {
  if (!p) return `${verb}...`;
  if (p.total) return `${verb} ${Math.round((p.loaded / p.total) * 100)}% (${fmtBytes(p.loaded)} of ${fmtBytes(p.total)})`;
  return `${verb} ${fmtBytes(p.loaded)}`;
}

/** Viewer-local time with its zone, for the small line under canonical UTC. Client only. */
export function fmtLocal(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    timeZoneName: "short",
  });
}
