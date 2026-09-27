"use client";

import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";
import { useMemo, useState } from "react";

import { LabeledSelect } from "@/components/layout/labeled-select";
import { Unavailable } from "@/components/layout/panel";
import type { EvalKey, EvalRun } from "@/lib/api";
import { sensorLabel } from "@/lib/format";
import { cn } from "@/lib/utils";
import { GapBarChart } from "@/features/evaluation/components/gap-bar-chart";

type Metric = "ssim" | "l1_k";

const METRICS: Record<Metric, { label: string; digits: number; higher: boolean }> = {
  ssim: { label: "SSIM", digits: 3, higher: true },
  l1_k: { label: "L1 (K)", digits: 2, higher: false },
};

/** One run broken down by sensor and gap duration against the linear blend: where the
 *  model gains, and how that gain changes as the gap widens. */
export function RunBreakdown({ runs, baseline }: { runs: EvalRun[]; baseline: EvalRun | null }) {
  const candidates = runs.filter((r) => r.per_key?.length);
  const defaultId = candidates.find((r) => r.run_id !== baseline?.run_id)?.run_id ?? candidates[0]?.run_id;
  const [runId, setRunId] = useState(defaultId);
  const [metric, setMetric] = useState<Metric>("ssim");
  const run = candidates.find((r) => r.run_id === runId) ?? candidates[0];

  // The blend value comes from the run's own test_baseline metrics, else from the
  // baseline run's score on the same sensor and gap.
  const baseMap = useMemo(() => {
    const m = new Map<string, EvalKey>();
    for (const k of baseline?.per_key ?? []) m.set(`${k.sensor}|${k.gap_min}`, k);
    return m;
  }, [baseline]);

  if (!run) {
    return <Unavailable>No run logged per-sensor, per-gap test metrics.</Unavailable>;
  }

  const isBaseline = run.run_id === baseline?.run_id;
  const blendOf = (k: EvalKey, m: Metric): number | null => {
    if (isBaseline) return null;
    const own = m === "ssim" ? k.blend_ssim : k.blend_l1_k;
    if (own != null) return own;
    const b = baseMap.get(`${k.sensor}|${k.gap_min}`);
    return b?.[m] ?? null;
  };

  const sensors = [...new Set(run.per_key.map((k) => k.sensor))].sort();
  const gaps = [...new Set(run.per_key.map((k) => k.gap_min))].sort((a, b) => a - b);
  const cell = new Map(run.per_key.map((k) => [`${k.sensor}|${k.gap_min}`, k]));
  const spec = METRICS[metric];

  const barMax = Math.max(
    0,
    ...run.per_key.flatMap((k) => [k.l1_k ?? 0, blendOf(k, "l1_k") ?? 0]),
  );

  return (
    <div>
      <div className="grid gap-4 p-4 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <LabeledSelect
          id="eval-run"
          label="Run"
          value={run.run_id}
          onValueChange={setRunId}
          options={candidates.map((r) => ({
            value: r.run_id,
            label: r.run_id === baseline?.run_id ? `${r.name} (baseline)` : r.name,
          }))}
        />
        <LabeledSelect
          id="eval-metric"
          label="Matrix metric"
          value={metric}
          onValueChange={(v) => setMetric(v as Metric)}
          options={(Object.keys(METRICS) as Metric[]).map((m) => ({ value: m, label: METRICS[m].label }))}
        />
      </div>
      {isBaseline ? (
        <p className="border-t border-rule px-4 py-2 text-xs text-ink-muted">
          This is the linear-blend baseline itself, so there is no blend column to compare against.
        </p>
      ) : null}

      <div className="overflow-x-auto border-t border-rule" role="region" aria-label="Sensor by gap matrix" tabIndex={0}>
        <table className="w-full text-sm">
          <caption className="sr-only">
            {spec.label} per sensor and gap for {run.name} against the linear blend
          </caption>
          <thead>
            <tr className="border-b border-rule text-left text-xs text-ink-muted">
              <th scope="col" className="px-4 py-2 font-medium">Sensor</th>
              {gaps.map((g) => (
                <th key={g} scope="col" className="px-4 py-2 text-right font-medium whitespace-nowrap">
                  {g} min gap
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-rule">
            {sensors.map((s) => (
              <tr key={s}>
                <th scope="row" className="px-4 py-2 text-left font-normal whitespace-nowrap text-ink">
                  {sensorLabel(s)}
                </th>
                {gaps.map((g) => {
                  const k = cell.get(`${s}|${g}`);
                  return (
                    <td key={g} className="px-4 py-2 text-right align-top whitespace-nowrap">
                      {k ? <MatrixCell model={k[metric] ?? null} blend={blendOf(k, metric)} {...spec} /> : <span className="text-ink-muted">-</span>}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="border-t border-rule px-4 py-2 text-xs text-ink-muted">
        Each cell: model value, blend value beneath, and the difference marked better or worse
        ({spec.higher ? "higher" : "lower"} {spec.label} is better).
      </p>

      <div className="border-t border-rule p-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-sm text-ink">L1 error (K) by gap duration</h3>
          <div className="flex gap-4 text-xs text-ink-muted" aria-hidden>
            <span className="flex items-center gap-1.5">
              <span className="inline-block size-2.5 bg-chart-1" /> {isBaseline ? run.name : "Model"}
            </span>
            {!isBaseline ? (
              <span className="flex items-center gap-1.5">
                <span className="inline-block size-2.5 bg-chart-4" /> Linear blend
              </span>
            ) : null}
          </div>
        </div>
        <p className="mt-1 text-xs text-ink-muted">Lower is better. All sensors share one scale.</p>
        <div className="mt-3 grid gap-6 sm:grid-cols-2 xl:grid-cols-3">
          {sensors.map((s) => (
            <GapBarChart
              key={s}
              sensor={s}
              max={barMax}
              bars={gaps
                .map((g) => cell.get(`${s}|${g}`))
                .filter((k): k is EvalKey => Boolean(k))
                .map((k) => ({ gap: k.gap_min, model: k.l1_k ?? null, blend: blendOf(k, "l1_k") }))}
            />
          ))}
        </div>
      </div>
    </div>
  );
}

function MatrixCell({
  model,
  blend,
  digits,
  higher,
}: {
  model: number | null;
  blend: number | null;
  digits: number;
  higher: boolean;
}) {
  const delta = model != null && blend != null ? model - blend : null;
  const better = delta === null || delta === 0 ? null : higher ? delta > 0 : delta < 0;
  const Icon = better === null ? Minus : delta! > 0 ? ArrowUpRight : ArrowDownRight;
  return (
    <div className="inline-flex flex-col items-end gap-0.5 tabular">
      <span className="text-ink">{model != null ? model.toFixed(digits) : "-"}</span>
      {blend != null ? <span className="text-xs text-ink-muted">blend {blend.toFixed(digits)}</span> : null}
      {delta !== null ? (
        <span
          className={cn(
            "inline-flex items-center gap-0.5 text-xs",
            better === true && "text-success",
            better === false && "text-error",
            better === null && "text-ink-muted",
          )}
        >
          <Icon aria-hidden className="size-3" />
          {delta > 0 ? "+" : ""}
          {delta.toFixed(digits)}
          <span className="ml-0.5">{better === null ? "equal" : better ? "better" : "worse"}</span>
        </span>
      ) : null}
    </div>
  );
}
