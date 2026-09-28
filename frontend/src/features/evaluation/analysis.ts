import type { EvalKey, EvalRun } from "@/lib/api";
import { sensorLabel } from "@/lib/format";

export type Metric = "ssim" | "l1_k";

export const METRICS: Record<Metric, { label: string; digits: number; higher: boolean; unit: string }> = {
  ssim: { label: "SSIM", digits: 3, higher: true, unit: "" },
  l1_k: { label: "L1 (K)", digits: 2, higher: false, unit: " K" },
};

export type Cell = {
  sensor: string;
  gap: number;
  model: Record<Metric, number | null>;
  blend: Record<Metric, number | null>;
};

/** Baselines the spec compares against. Only the linear blend is measured today; the others
 *  are listed so their absence is visible, never filled with a number. */
export const BASELINES = [
  { id: "blend", name: "Linear blend", note: "per-pixel average of T0 and T2" },
  { id: "repeat", name: "Frame repetition", note: "T1 = T0" },
  { id: "flow", name: "Classical optical flow", note: "Farneback / TV-L1 warp" },
  { id: "zeroshot", name: "Published zero-shot models", note: "e.g. RIFE, FILM, applied without fine-tuning" },
] as const;

export function isBaseline(run: EvalRun, baseline: EvalRun | null) {
  return run.run_id === baseline?.run_id;
}

/** Model and blend value per sensor x gap. The blend comes from the run's own test_baseline
 *  metrics, else from the baseline run's score on the same sensor and gap. */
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

/** Plain statements of what the numbers show, for the report conclusion. Every sentence is
 *  computed from the cells; when a figure is absent the sentence says so. */
export function conclusions(run: EvalRun, baseline: EvalRun | null, cells: Cell[]): string[] {
  const out: string[] = [];
  const scored = cells.filter((c) => c.model.ssim != null);
  if (!scored.length) {
    return [`${run.name} logged no per-sensor, per-gap test SSIM, so no breakdown can be drawn.`];
  }

  const mean = run.test?.ssim_mean;
  const bmean = baseline && !isBaseline(run, baseline) ? baseline.test?.ssim_mean : null;
  if (mean != null) {
    out.push(
      bmean != null
        ? `Mean test SSIM is ${f3(mean)} against ${f3(bmean)} for the linear blend (${signed(mean - bmean)}).`
        : `Mean test SSIM is ${f3(mean)}; the linear-blend run's mean is missing, so the aggregate is not compared.`,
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
  } else if (!isBaseline(run, baseline)) {
    out.push("No linear-blend figures exist for these cells, so the gain over the baseline is missing.");
  }

  const weakest = scored.reduce((a, b) => (b.model.ssim! < a.model.ssim! ? b : a));
  out.push(`Weakest cell: ${sensorLabel(weakest.sensor)} at ${weakest.gap} min gap, SSIM ${f3(weakest.model.ssim!)}.`);

  // Degradation with gap: first to last gap per sensor.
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
  } else {
    out.push("Each sensor was scored at a single gap duration, so degradation with gap cannot be read from this run.");
  }

  out.push(
    "Frame repetition, classical optical flow and published zero-shot models are not measured, so the model is compared against the linear blend only.",
  );
  out.push("Per-regime scores (fair weather, cyclone, convection) are not measured; the per-sensor breakdown may still hide regime disparity.");
  return out;
}

/** Figures the spec asks for that the pipeline does not produce yet. */
export const MISSING_FIGURES = [
  "Per-regime breakdown (fair weather, cyclone, severe convection)",
  "Frame repetition, classical flow and zero-shot baselines",
  "Error maps and SSIM heatmaps aggregated over the test split (per-frame maps are on Inference)",
  "Flow overlays and divergence fields",
  "Power spectrum of prediction against ground truth",
  "SHAP attribution over scene statistics",
];

/** Default run: the one behind the served model if it has a breakdown, else the best
 *  non-baseline run by SSIM. */
export function defaultRunId(runs: EvalRun[], baseline: EvalRun | null, servedRunId: string | null): string | undefined {
  const withKeys = runs.filter((r) => r.per_key?.length);
  if (servedRunId && withKeys.some((r) => r.run_id === servedRunId)) return servedRunId;
  return withKeys.find((r) => r.run_id !== baseline?.run_id)?.run_id ?? withKeys[0]?.run_id;
}
