import type { EvalKey, EvalRun } from "@/lib/api";
import type { SensorLabeler } from "@/lib/config";

/** Per-cell metrics the evaluation runs carry; labels and digits come from /v1/config. */
export const MATRIX_METRICS = ["ssim", "l1_k"] as const;
export type Metric = (typeof MATRIX_METRICS)[number];

export type Cell = {
  sensor: string;
  gap: number;
  model: Record<Metric, number | null>;
  blend: Record<Metric, number | null>;
};

export function isBaseline(run: EvalRun, baseline: EvalRun | null) {
  return run.run_id === baseline?.run_id;
}

/** Blend from the run's own test_baseline metrics, else the baseline run's same-cell score. */
export function cellsOf(run: EvalRun, baseline: EvalRun | null): Cell[] {
  const base = new Map<string, EvalKey>((baseline?.per_key ?? []).map((k) => [`${k.sensor}|${k.gap_min}`, k]));
  const self = isBaseline(run, baseline);
  return (run.per_key ?? [])
    .map((k) => {
      const b = base.get(`${k.sensor}|${k.gap_min}`);
      return {
        sensor: k.sensor,
        gap: k.gap_min,
        model: { ssim: k.ssim ?? null, l1_k: k.l1_k ?? null },
        blend: self
          ? { ssim: null, l1_k: null }
          : { ssim: k.blend_ssim ?? b?.ssim ?? null, l1_k: k.blend_l1_k ?? b?.l1_k ?? null },
      };
    })
    .sort((a, b) => a.sensor.localeCompare(b.sensor) || a.gap - b.gap);
}

const f3 = (v: number) => v.toFixed(3);
const signed = (v: number, d = 3) => `${v > 0 ? "+" : ""}${v.toFixed(d)}`;

/** Report conclusion sentences computed from the cells; an absent figure is said so. */
export function conclusions(
  run: EvalRun,
  baseline: EvalRun | null,
  cells: Cell[],
  sensorLabel: SensorLabeler,
): string[] {
  const out: string[] = [];
  const scored = cells.filter((c) => c.model.ssim != null);
  if (!scored.length) {
    return [`${run.name}: no per-sensor test SSIM.`];
  }

  const mean = run.test?.ssim_mean;
  const bmean = baseline && !isBaseline(run, baseline) ? baseline.test?.ssim_mean : null;
  if (mean != null) {
    out.push(
      bmean != null
        ? `Mean test SSIM is ${f3(mean)} against ${f3(bmean)} for the linear blend (${signed(mean - bmean)}).`
        : `Mean test SSIM is ${f3(mean)}.`,
    );
  }

  const paired = scored.filter((c) => c.blend.ssim != null);
  if (paired.length) {
    const deltas = paired.map((c) => ({ c, d: c.model.ssim! - c.blend.ssim! }));
    const wins = deltas.filter((x) => x.d > 0).length;
    const best = deltas.reduce((a, b) => (b.d > a.d ? b : a));
    const worst = deltas.reduce((a, b) => (b.d < a.d ? b : a));
    out.push(
      `The model beats the linear blend on SSIM in ${wins} of ${paired.length} sensor × gap cells. Largest gain: ${sensorLabel(best.c.sensor)} at ${best.c.gap} min (${signed(best.d)}); ${
        worst.d < 0
          ? `largest deficit: ${sensorLabel(worst.c.sensor)} at ${worst.c.gap} min (${signed(worst.d)}).`
          : `smallest gain: ${sensorLabel(worst.c.sensor)} at ${worst.c.gap} min (${signed(worst.d)}).`
      }`,
    );
  }

  const weakest = scored.reduce((a, b) => (b.model.ssim! < a.model.ssim! ? b : a));
  out.push(`Weakest cell: ${sensorLabel(weakest.sensor)} at ${weakest.gap} min gap, SSIM ${f3(weakest.model.ssim!)}.`);

  const bySensor = new Map<string, Cell[]>();
  for (const c of scored) bySensor.set(c.sensor, [...(bySensor.get(c.sensor) ?? []), c]);
  const drops = [...bySensor.entries()]
    .map(([s, cs]) => {
      const sorted = cs.sort((a, b) => a.gap - b.gap);
      const first = sorted[0];
      const last = sorted.at(-1)!;
      return first.gap === last.gap ? null : { s, first, last, drop: first.model.ssim! - last.model.ssim! };
    })
    .filter((x): x is NonNullable<typeof x> => x !== null);
  if (drops.length) {
    const steep = drops.reduce((a, b) => (b.drop > a.drop ? b : a));
    out.push(
      `SSIM ${steep.drop >= 0 ? "falls" : "rises"} as the gap widens; steepest on ${sensorLabel(steep.s)}, from ${f3(steep.first.model.ssim!)} at ${steep.first.gap} min to ${f3(steep.last.model.ssim!)} at ${steep.last.gap} min.`,
    );
  }

  return out;
}

/** The served model's run if it has a breakdown, else the best non-baseline run by SSIM. */
export function defaultRunId(runs: EvalRun[], baseline: EvalRun | null, servedRunId: string | null): string | undefined {
  const withKeys = runs.filter((r) => r.per_key?.length);
  if (servedRunId && withKeys.some((r) => r.run_id === servedRunId)) return servedRunId;
  return withKeys.find((r) => r.run_id !== baseline?.run_id)?.run_id ?? withKeys[0]?.run_id;
}

/** Shared y-domain over every model and blend SSIM, padded and rounded to 0.05. */
export function ssimDomain(cells: Cell[]): [number, number] {
  const v = cells.flatMap((c) => [c.model.ssim, c.blend.ssim]).filter((x): x is number => x != null);
  if (!v.length) return [0, 1];
  const lo = Math.max(0, Math.floor((Math.min(...v) - 0.02) * 20) / 20);
  const hi = Math.min(1, Math.ceil((Math.max(...v) + 0.02) * 20) / 20);
  return [lo, hi > lo ? hi : lo + 0.05];
}
