import type { Metadata } from "next";
import Link from "next/link";

import { EmptyState, ProbeNotice, TableScroll } from "@/components/layout/panel";
import { Status } from "@/components/layout/status";
import { cellsOf, conclusions, defaultRunId, isBaseline } from "@/features/evaluation/analysis";
import { BaselineTable } from "@/features/evaluation/components/baseline-table";
import { DegradationChart, ssimDomain } from "@/features/evaluation/components/degradation-chart";
import { PrintButton } from "@/features/evaluation/components/print-button";
import { probe, type EvaluationRuns, type ModelInfo } from "@/lib/api";
import { getConfig, labeler, specOf, summaryMetrics } from "@/lib/config";
import { fmtNum, fmtTime } from "@/lib/format";
import { firstParam, type SearchParams } from "@/lib/url-state";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: "Evaluation report · Antara" };

/** Figures the spec asks for but the pipeline lacks are listed as missing. */
export default async function Page({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const sp = await searchParams;
  const [cfg, res, info] = await Promise.all([
    getConfig(),
    probe<EvaluationRuns>("/v1/evaluation/runs", { timeoutMs: 15_000 }),
    probe<ModelInfo>("/v1/model/info"),
  ]);
  const data = res.state === "ok" && res.data.available !== false ? res.data : null;
  const baseline = data?.baseline ?? null;
  const runs = data ? [...(data.runs ?? []), ...(baseline && !data.runs?.some((r) => r.run_id === baseline.run_id) ? [baseline] : [])] : [];
  const servedRunId = info.state === "ok" ? (info.data.registry?.run_id ?? null) : null;
  const runId = firstParam(sp, "run") ?? defaultRunId(runs, baseline, servedRunId);
  const run = runs.find((r) => r.run_id === runId) ?? null;
  const cells = run ? cellsOf(run, baseline) : [];
  const sensors = [...new Set(cells.map((c) => c.sensor))].sort();
  const gaps = [...new Set(cells.map((c) => c.gap))].sort((a, b) => a - b);
  const cell = new Map(cells.map((c) => [`${c.sensor}|${c.gap}`, c]));
  const lineage = info.state === "ok" && run && run.run_id === servedRunId ? info.data.lineage : null;
  const generated = new Date().toISOString();
  if (!cfg) return null; // the root layout shows the config notice
  const sensorLabel = labeler(cfg);
  const ssim = specOf(cfg, "ssim");
  const l1 = specOf(cfg, "l1_k");
  const l1Name = l1.unit ? `${l1.label} ${l1.unit}` : l1.label;

  return (
    <article className="mx-auto max-w-5xl space-y-6 p-4 text-sm sm:p-6 print:max-w-none print:p-0">
      <div className="flex flex-wrap items-center justify-between gap-3 print-hidden">
        <Link href={`/evaluation${run ? `?run=${encodeURIComponent(run.run_id)}` : ""}`} className="text-primary hover:underline">
          Back to Evaluation
        </Link>
        {run ? <PrintButton /> : null}
      </div>

      <header className="border-b pb-3">
        <p className="text-xs text-ink-muted">Antara · evaluation report · test split</p>
        <h1 className="mt-1 text-xl font-semibold text-ink">{run ? run.name : "Evaluation report"}</h1>
        <dl className="mt-2 grid gap-x-6 gap-y-1 text-xs text-ink-muted sm:grid-cols-2">
          <div>
            <dt className="inline">Generated: </dt>
            <dd className="inline font-mono">{fmtTime(generated)}</dd>
          </div>
          <div>
            <dt className="inline">Experiment: </dt>
            <dd className="inline font-mono">{data?.experiment ?? "-"}</dd>
          </div>
          {run ? (
            <>
              <div>
                <dt className="inline">Run ID: </dt>
                <dd className="inline font-mono break-all">{run.run_id}</dd>
              </div>
              <div>
                <dt className="inline">Model · trained on: </dt>
                <dd className="inline">
                  {run.model ?? "-"} · {run.train_sensors?.split(",").map(sensorLabel).join(", ") ?? "-"}
                </dd>
              </div>
              <div>
                <dt className="inline">Served in production: </dt>
                <dd className="inline">{run.run_id === servedRunId ? "yes" : "no"}</dd>
              </div>
              <div>
                <dt className="inline">Code: </dt>
                <dd className="inline font-mono">{lineage?.git_sha ?? "-"}</dd>
              </div>
            </>
          ) : null}
        </dl>
      </header>

      <ProbeNotice result={res} endpoint="GET /v1/evaluation/runs" label="Evaluation runs" contract="v1" className="overflow-hidden rounded-xl border" />
      {data && !run ? (
        <EmptyState className="rounded-lg border">
          {runId ? `No run ${runId} in the experiment.` : "No run with per-sensor test metrics."}
        </EmptyState>
      ) : null}

      {run ? (
        <>
          <section aria-labelledby="r-conclusion">
            <h2 id="r-conclusion" className="text-base font-semibold text-ink">
              1. Conclusion
            </h2>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-ink">
              {conclusions(run, baseline, cells, sensorLabel).map((c) => (
                <li key={c}>{c}</li>
              ))}
            </ul>
          </section>

          <section aria-labelledby="r-baselines" className="overflow-hidden rounded-xl border">
            <h2 id="r-baselines" className="border-b border-rule px-4 py-2 text-base font-semibold text-ink">
              2. Against the baseline
            </h2>
            <BaselineTable run={run} baseline={baseline} metrics={summaryMetrics(cfg)} />
          </section>

          <section aria-labelledby="r-matrix" className="overflow-hidden rounded-xl border">
            <h2 id="r-matrix" className="border-b border-rule px-4 py-2 text-base font-semibold text-ink">
              3. Per sensor and gap duration
            </h2>
            {cells.length ? (
              <TableScroll label="Per sensor and gap">
                <table className="w-full text-sm">
                  <caption className="sr-only">
                    {ssim.label} and {l1.label} per sensor and gap, model against the linear blend
                  </caption>
                  <thead>
                    <tr className="border-b border-rule text-left text-xs text-ink-muted">
                      <th scope="col" className="px-3 py-2 font-medium">Sensor</th>
                      <th scope="col" className="px-3 py-2 text-right font-medium">Gap</th>
                      <th scope="col" className="px-3 py-2 text-right font-medium">{ssim.label} model</th>
                      <th scope="col" className="px-3 py-2 text-right font-medium">{ssim.label} blend</th>
                      <th scope="col" className="px-3 py-2 text-right font-medium">{l1Name} model</th>
                      <th scope="col" className="px-3 py-2 text-right font-medium">{l1Name} blend</th>
                      <th scope="col" className="px-3 py-2 font-medium">Verdict ({ssim.label})</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-rule">
                    {sensors.flatMap((s) =>
                      gaps.map((g) => {
                        const c = cell.get(`${s}|${g}`);
                        if (!c) return null;
                        const d = c.model.ssim != null && c.blend.ssim != null ? c.model.ssim - c.blend.ssim : null;
                        return (
                          <tr key={`${s}|${g}`}>
                            <th scope="row" className="px-3 py-1.5 text-left font-normal">{sensorLabel(s)}</th>
                            <td className="px-3 py-1.5 text-right tabular">{g} min</td>
                            <td className="px-3 py-1.5 text-right tabular">{fmtNum(c.model.ssim, ssim.digits)}</td>
                            <td className="px-3 py-1.5 text-right tabular">{c.blend.ssim != null ? fmtNum(c.blend.ssim, ssim.digits) : "-"}</td>
                            <td className="px-3 py-1.5 text-right tabular">{fmtNum(c.model.l1_k, l1.digits)}</td>
                            <td className="px-3 py-1.5 text-right tabular">{c.blend.l1_k != null ? fmtNum(c.blend.l1_k, l1.digits) : "-"}</td>
                            <td className="px-3 py-1.5">
                              {d == null ? (
                                <Status tone="neutral">{isBaseline(run, baseline) ? "Baseline run" : "Not comparable"}</Status>
                              ) : d > 0 ? (
                                <Status tone="good">Better {`+${d.toFixed(3)}`}</Status>
                              ) : d < 0 ? (
                                <Status tone="bad">Worse {d.toFixed(3)}</Status>
                              ) : (
                                <Status tone="neutral">Equal</Status>
                              )}
                            </td>
                          </tr>
                        );
                      }),
                    )}
                  </tbody>
                </table>
              </TableScroll>
            ) : (
              <EmptyState>No per-sensor test metrics</EmptyState>
            )}
          </section>

          {cells.length ? (
            <section aria-labelledby="r-degradation" className="overflow-hidden rounded-xl border">
              <h2 id="r-degradation" className="border-b border-rule px-4 py-2 text-base font-semibold text-ink">
                4. Degradation with gap duration, {ssim.label}
              </h2>
              <div className="grid gap-6 p-4 sm:grid-cols-3">
                {sensors.map((s) => (
                  <DegradationChart key={s} sensor={s} label={sensorLabel(s)} cells={cells} domain={ssimDomain(cells)} />
                ))}
              </div>
            </section>
          ) : null}

          <footer className="border-t border-rule pt-2 text-xs text-ink-muted">
            Source: MLflow experiment {data?.experiment}, metrics test/*.
          </footer>
        </>
      ) : null}
    </article>
  );
}
