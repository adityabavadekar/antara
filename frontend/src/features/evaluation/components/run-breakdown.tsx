"use client";

import { ArrowDownRight, ArrowUpRight, FileText, Minus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { LabeledSelect } from "@/components/layout/labeled-select";
import { EmptyState } from "@/components/layout/panel";
import { Button } from "@/components/ui/button";
import { SensorToggles } from "@/components/layout/sensor-filter";
import { useConfig, useSensorLabel } from "@/components/config-provider";
import type { EvalRun, MetricSpec } from "@/lib/api";
import { metricSpec, summaryMetrics } from "@/lib/config";
import { setUrlParams } from "@/lib/url-state";
import { cn } from "@/lib/utils";
import { MATRIX_METRICS, cellsOf, isBaseline, type Cell, type Metric } from "@/features/evaluation/analysis";
import { BaselineTable } from "@/features/evaluation/components/baseline-table";
import { DegradationChart, ssimDomain } from "@/features/evaluation/components/degradation-chart";
import { GapBarChart } from "@/features/evaluation/components/gap-bar-chart";

/** Run, metric and sensors live in the URL (`?run=&metric=&sensors=`). */
export function RunBreakdown({
  runs,
  baseline,
  initialRun,
  initialMetric,
  initialSensors,
}: {
  runs: EvalRun[];
  baseline: EvalRun | null;
  initialRun: string | undefined;
  initialMetric: string | undefined;
  initialSensors: string[];
}) {
  const cfg = useConfig();
  const sensorLabel = useSensorLabel();
  const specs = Object.fromEntries(MATRIX_METRICS.map((k) => [k, metricSpec(cfg, k)])) as Record<Metric, MetricSpec>;
  const candidates = runs.filter((r) => r.per_key?.length);
  const [runId, setRunId] = useState(
    candidates.some((r) => r.run_id === initialRun) ? initialRun : candidates[0]?.run_id,
  );
  const [metric, setMetric] = useState<Metric>(initialMetric === "l1_k" ? "l1_k" : "ssim");
  const run = candidates.find((r) => r.run_id === runId) ?? candidates[0];
  const cells = run ? cellsOf(run, baseline) : [];
  const allSensors = [...new Set(cells.map((c) => c.sensor))].sort();
  const valid = initialSensors.filter((s) => allSensors.includes(s));
  const [picked, setPicked] = useState<string[] | null>(valid.length ? valid : null);
  const sensors = picked?.filter((s) => allSensors.includes(s)).length ? picked.filter((s) => allSensors.includes(s)) : allSensors;

  if (!run) {
    return (
      <EmptyState>No per-sensor test metrics</EmptyState>
    );
  }

  const self = isBaseline(run, baseline);
  const gaps = [...new Set(cells.map((c) => c.gap))].sort((a, b) => a - b);
  const cell = new Map(cells.map((c) => [`${c.sensor}|${c.gap}`, c]));
  const spec = specs[metric];
  const title = (m: MetricSpec) => (m.unit ? `${m.label} (${m.unit})` : m.label);
  const shown = cells.filter((c) => sensors.includes(c.sensor));
  const barMax = Math.max(0, ...cells.flatMap((c) => [c.model.l1_k ?? 0, c.blend.l1_k ?? 0]));
  const domain = ssimDomain(cells);

  return (
    <div>
      <div className="grid gap-4 border-b px-4 pb-4 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_auto] sm:items-end">
        <LabeledSelect
          id="eval-run"
          label="Run"
          value={run.run_id}
          onValueChange={(v) => {
            setRunId(v);
            setUrlParams({ run: v });
          }}
          options={candidates.map((r) => ({
            value: r.run_id,
            label: r.run_id === baseline?.run_id ? `${r.name} (baseline)` : r.name,
          }))}
        />
        <LabeledSelect
          id="eval-metric"
          label="Matrix metric"
          value={metric}
          onValueChange={(v) => {
            setMetric(v as Metric);
            setUrlParams({ metric: v === "ssim" ? null : v });
          }}
          options={MATRIX_METRICS.map((m) => ({ value: m, label: title(specs[m]) }))}
        />
        <Button asChild>
          <Link href={`/evaluation/report?run=${encodeURIComponent(run.run_id)}`}>
            <FileText aria-hidden />
            Export report
          </Link>
        </Button>
        <div className="sm:col-span-3">
          <SensorToggles
            sensors={allSensors}
            selected={sensors}
            onChange={setPicked}
          />
        </div>
      </div>

      <section aria-labelledby="eval-baselines-h">
        <h3 id="eval-baselines-h" className="px-4 pt-3 pb-2 text-sm font-semibold text-ink">
          Against the baseline, test split
        </h3>
        <BaselineTable run={run} baseline={baseline} metrics={summaryMetrics(cfg)} />
      </section>

      <section aria-labelledby="eval-matrix-h" className="border-t border-rule">
        <h3 id="eval-matrix-h" className="px-4 pt-3 pb-2 text-sm font-semibold text-ink">
          {title(spec)} per sensor and gap, against the linear blend
        </h3>
        {self ? <p className="px-4 pb-2 text-xs text-ink-muted">Baseline run</p> : null}
        <div className="overflow-x-auto border-t border-rule" role="region" aria-label="Sensor by gap matrix" tabIndex={0}>
          <table className="w-full text-sm">
            <caption className="sr-only">
              {title(spec)} per sensor and gap for {run.name} against the linear blend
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
                    const c = cell.get(`${s}|${g}`);
                    return (
                      <td key={g} className="px-4 py-2 text-right align-top whitespace-nowrap">
                        {c ? (
                          <MatrixCell
                            model={c.model[metric]}
                            blend={c.blend[metric]}
                            digits={spec.digits}
                            higher={spec.higher_is_better}
                          />
                        ) : (
                          <span className="text-ink-muted">not scored</span>
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="border-t border-rule px-4 py-2 text-xs text-ink-muted">
          {spec.higher_is_better ? "Higher" : "Lower"} is better
        </p>
      </section>

      <section aria-labelledby="eval-degradation-h" className="border-t border-rule p-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 id="eval-degradation-h" className="text-sm font-semibold text-ink">
            Degradation with gap duration, {specs.ssim.label}
          </h3>
          <Legend self={self} runName={run.name} dashed />
        </div>
        <p className="mt-1 text-xs text-ink-muted">
          {specs.ssim.higher_is_better ? "Higher" : "Lower"} is better. Shared scale.
        </p>
        <div className="mt-3 grid gap-6 sm:grid-cols-2 xl:grid-cols-3">
          {sensors.map((s) => (
            <DegradationChart key={s} sensor={s} label={sensorLabel(s)} cells={shown} domain={domain} />
          ))}
        </div>
      </section>

      <section aria-labelledby="eval-l1-h" className="border-t border-rule p-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 id="eval-l1-h" className="text-sm font-semibold text-ink">
            {title(specs.l1_k)} by gap duration
          </h3>
          <Legend self={self} runName={run.name} />
        </div>
        <p className="mt-1 text-xs text-ink-muted">
          {specs.l1_k.higher_is_better ? "Higher" : "Lower"} is better. Shared scale.
        </p>
        <div className="mt-3 grid gap-6 sm:grid-cols-2 xl:grid-cols-3">
          {sensors.map((s) => (
            <GapBarChart
              key={s}
              label={sensorLabel(s)}
              max={barMax}
              bars={shown
                .filter((c: Cell) => c.sensor === s)
                .map((c) => ({ gap: c.gap, model: c.model.l1_k, blend: c.blend.l1_k }))}
            />
          ))}
        </div>
      </section>

    </div>
  );
}

function Legend({ self, runName, dashed }: { self: boolean; runName: string; dashed?: boolean }) {
  return (
    <div className="flex gap-4 text-xs text-ink-muted" aria-hidden>
      <span className="flex items-center gap-1.5">
        <span className="inline-block size-2.5 bg-chart-1" /> {self ? runName : "Model"}
      </span>
      {!self ? (
        <span className="flex items-center gap-1.5">
          {dashed ? (
            <span className="inline-block w-5 border-t-2 border-dashed border-chart-4" />
          ) : (
            <span className="inline-block size-2.5 bg-chart-4" />
          )}
          Linear blend
        </span>
      ) : null}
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
