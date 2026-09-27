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

export type Health = {
  status: string;
  version: string;
  model_loaded: boolean;
  model_alias: string;
};

export interface InterpolateRequest {
  date: string;
  sensor: string;
  alias?: string;
}

export interface InterpolateResponse {
  status: string;
  sensor: string;
  date: string;
  requested_gap_min: number;
  model_version: string;
  bt_min_kelvin: number;
  bt_max_kelvin: number;
  valid_bt_range: boolean;
}

export function requestInterpolation(payload: InterpolateRequest): Promise<InterpolateResponse> {
  return api<InterpolateResponse>("/api/v1/inference/interpolate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export interface DriftReport {
  new_frames_count: number;
  days_since_last_run: number;
  trigger_retrain: boolean;
  trigger_reason?: string;
}

export function fetchDriftReport(sensor: string = "goes19"): Promise<DriftReport> {
  return api<DriftReport>(`/api/v1/monitoring/drift/${sensor}`);
}
