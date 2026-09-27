// src/lib/api.ts
export const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

export interface Health {
  status: string;
  version: string;
  model: string;
  origin?: string;
}

export async function getHealth(): Promise<Health> {
  try {
    const res = await fetch(`${API_BASE}/health`, { cache: "no-store" });
    if (!res.ok) throw new Error("API Offline");
    return await res.json();
  } catch {
    return { status: "offline", version: "-", model: "none loaded" };
  }
}

// Backwards compatibility object for health-card.tsx
export const api = {
  health: getHealth,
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

export async function requestInterpolation(payload: InterpolateRequest): Promise<InterpolateResponse> {
  const res = await fetch(`${API_BASE}/api/v1/inference/interpolate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

  if (!res.ok) {
    throw new Error(`Interpolation failed: ${res.statusText}`);
  }

  return res.json();
}

export async function fetchDriftReport(sensor: string = "goes19") {
  const res = await fetch(`${API_BASE}/api/v1/monitoring/drift/${sensor}`, {
    cache: "no-store",
  });

  if (!res.ok) {
    throw new Error(`Failed to fetch drift report for ${sensor}`);
  }

  return res.json();
}