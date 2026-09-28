import type { EvalRun, EvaluationRuns, ModelInfo, ModelVersion } from "@/lib/api";

/** Registry version holding the serving alias. */
export function servingVersion(info: ModelInfo): ModelVersion | null {
  return (info.versions ?? []).find((v) => v.aliases?.includes(info.alias)) ?? null;
}

/** A version waiting on approval: one holding a challenger-style alias but not the serving
 *  alias. The promotion flow (promote-model.yaml) assigns `challenger` before approval. */
export function challengerVersion(info: ModelInfo): { version: ModelVersion; alias: string } | null {
  for (const v of info.versions ?? []) {
    if (v.aliases?.includes(info.alias)) continue;
    const alias = v.aliases?.find((a) => /challenger|candidate/i.test(a));
    if (alias) return { version: v, alias };
  }
  return null;
}

export type ScoreRow = {
  sensor: string;
  gap_min: number;
  ssim: number | null;
  l1_k: number | null;
  blend_ssim: number | null;
  blend_l1_k: number | null;
};

/** Per sensor x gap test scores of the served model: the model card's `per_sensor` when the
 *  API provides it (contract v2), else the evaluation run that produced the served version. */
export function perSensorScores(
  info: ModelInfo,
  runs: EvaluationRuns | null,
): { rows: ScoreRow[]; source: string } | null {
  const card = info.card?.per_sensor;
  if (card?.length) {
    return {
      rows: card.map((r) => ({
        sensor: r.sensor,
        gap_min: r.gap_min,
        ssim: r.ssim ?? null,
        l1_k: r.l1_k ?? null,
        blend_ssim: r.blend_ssim ?? null,
        blend_l1_k: r.blend_l1_k ?? null,
      })),
      source: "model card",
    };
  }
  const runId = info.registry?.run_id;
  const run: EvalRun | undefined = runId ? runs?.runs?.find((r) => r.run_id === runId) : undefined;
  if (!run?.per_key?.length) return null;
  const base = new Map((runs?.baseline?.per_key ?? []).map((k) => [`${k.sensor}|${k.gap_min}`, k]));
  return {
    rows: run.per_key.map((k) => {
      const b = base.get(`${k.sensor}|${k.gap_min}`);
      return {
        sensor: k.sensor,
        gap_min: k.gap_min,
        ssim: k.ssim ?? null,
        l1_k: k.l1_k ?? null,
        blend_ssim: k.blend_ssim ?? b?.ssim ?? null,
        blend_l1_k: k.blend_l1_k ?? b?.l1_k ?? null,
      };
    }),
    source: `evaluation run ${run.name}`,
  };
}

/** `triplets_{split}_{sensor}_gap{g}` params logged by training (training/data.py counts()). */
export function tripletSplitCounts(params: Record<string, string> | null | undefined) {
  const out: { split: string; sensor: string; gap_min: number; n: number }[] = [];
  for (const [k, v] of Object.entries(params ?? {})) {
    const m = /^triplets_(train|val|test)_(.+)_gap(\d+)$/.exec(k);
    if (m && Number.isFinite(Number(v))) out.push({ split: m[1], sensor: m[2], gap_min: Number(m[3]), n: Number(v) });
  }
  return out;
}
