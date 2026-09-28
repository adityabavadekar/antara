/** Formatting shared by every route. All times render in UTC with a fixed pattern so the
 *  server and the browser produce identical text (no hydration drift from locales). */

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${d.toISOString().slice(0, 16).replace("T", " ")}Z`;
}

/** Time of day only, for dense rails where the date is shown elsewhere. */
export function fmtClock(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toISOString().slice(11, 16);
}

export function fmtNum(v: number | null | undefined, digits = 1): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "-";
  return v.toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function fmtInt(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "-";
  return Math.round(v).toLocaleString("en-US");
}

export function fmtPct(v: number | null | undefined, digits = 1): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "-";
  return `${(v * 100).toFixed(digits)}%`;
}

export function fmtMinutes(min: number | null | undefined): string {
  if (min === null || min === undefined || Number.isNaN(min)) return "-";
  if (min < 120) return `${Math.round(min)} min`;
  const h = min / 60;
  if (h < 48) return `${h.toFixed(1)} h`;
  return `${(h / 24).toFixed(1)} d`;
}

/** Seconds as a compact duration: 5400 -> "1.5 h". */
export function fmtDuration(s: number | null | undefined): string {
  if (s === null || s === undefined || Number.isNaN(s)) return "-";
  if (s < 90) return `${Math.round(s)} s`;
  return fmtMinutes(s / 60);
}

/** Sensor ids from params.yaml, in ingest order. Used only when the API cannot list them. */
export const DEFAULT_SENSORS = ["goes19", "himawari9", "insat3ds"] as const;

const SENSOR_LABELS: Record<string, string> = {
  goes19: "GOES-19",
  himawari9: "Himawari-9",
  insat3ds: "INSAT-3DS",
  insat3dr: "INSAT-3DR",
};

export function sensorLabel(sensor: string): string {
  return SENSOR_LABELS[sensor] ?? sensor;
}
