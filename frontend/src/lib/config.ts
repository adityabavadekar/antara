import { cache } from "react";

import { fetchConfig, type AppConfig, type MetricSpec } from "@/lib/api";

/** Per-request memo for server components; the fetch itself revalidates every 300 s. */
export const getConfig = cache(fetchConfig);

export type SensorLabeler = (id: string) => string;

export function labeler(cfg: AppConfig | null): SensorLabeler {
  const map = new Map((cfg?.sensors ?? []).map((s) => [s.id, s.label]));
  return (id) => map.get(id) ?? id;
}

export async function getSensorLabel(): Promise<SensorLabeler> {
  return labeler(await getConfig());
}

/** First sensor with local frames, else the first listed. */
export function defaultSensor(cfg: AppConfig): string {
  const best = cfg.sensors.reduce<(typeof cfg.sensors)[number] | undefined>(
    (a, s) => (s.local_frames > (a?.local_frames ?? 0) ? s : a),
    undefined,
  );
  return (best ?? cfg.sensors[0])?.id ?? "";
}

export function metricSpec(cfg: AppConfig, key: string): MetricSpec | undefined {
  return cfg.metrics.find((m) => m.key === key);
}

/** A catalog entry for a fixed column; a bare key only when the API lacks it. */
export function specOf(cfg: AppConfig | null, key: string): MetricSpec {
  return cfg?.metrics.find((m) => m.key === key) ?? { key, label: key, unit: "", digits: 2, higher_is_better: true };
}

export async function getMetricSpecs(...keys: string[]): Promise<MetricSpec[]> {
  const cfg = await getConfig();
  return keys.map((k) => specOf(cfg, k));
}

export function diceMetric(cfg: AppConfig): MetricSpec | undefined {
  return cfg.metrics.find((m) => m.key.startsWith("dice_"));
}

export function classifyTemperature(cfg: AppConfig, k: number): string {
  const classes = cfg.bt_classes;
  if (!Number.isFinite(k)) return classes[0]?.label ?? "";
  return classes.find((c) => c.below_k === null || k < c.below_k)?.label ?? "";
}

/** The headline metrics for run summaries, in order: SSIM, MAE, PSNR, Dice. */
export function summaryMetrics(cfg: AppConfig): MetricSpec[] {
  return [metricSpec(cfg, "ssim"), metricSpec(cfg, "l1_k"), metricSpec(cfg, "psnr"), diceMetric(cfg)].filter(
    (m): m is MetricSpec => m !== undefined,
  );
}

/** Column heading: label, unit and the better direction. */
export function metricHeading(m: MetricSpec): string {
  return `${m.label}${m.unit ? ` ${m.unit}` : ""} ${m.higher_is_better ? "↑" : "↓"}`;
}
