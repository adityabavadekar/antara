import type { Metadata } from "next";
import Link from "next/link";

import { EmptyState, ProbeNotice, TableScroll } from "@/components/layout/panel";
import { Status } from "@/components/layout/status";
import { MISSING_FIGURES, cellsOf, conclusions, defaultRunId, isBaseline } from "@/features/evaluation/analysis";
import { BaselineTable } from "@/features/evaluation/components/baseline-table";
import { DegradationChart, ssimDomain } from "@/features/evaluation/components/degradation-chart";
import { PrintButton } from "@/features/evaluation/components/print-button";
import { probe, type EvaluationRuns, type ModelInfo } from "@/lib/api";
import { fmtNum, fmtTime, sensorLabel } from "@/lib/format";
import { firstParam, type SearchParams } from "@/lib/url-state";

export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: "Evaluation report · Antara" };

/** A plain document of one run's evaluation, for print or "Save as PDF". The conclusion is
 *  computed from the numbers; every figure the spec asks for but the pipeline lacks is listed
 *  as missing. */
export default async function Page({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const sp = await searchParams;
  const [res, info] = await Promise.all([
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

  return (
    <article className="mx-auto max-w-5xl space-y-6 p-4 text-sm sm:p-6 print:max-w-none print:p-0">
      <div className="flex flex-wrap items-center justify-between gap-3 print-hidden">
        <Link href={`/evaluation${run ? `?run=${encodeURIComponent(run.run_id)}` : ""}`} className="text-primary hover:underline">
          Back to Evaluation
        </Link>
        {run ? <PrintButton /> : null}
      </div>

      <header className="border-b-2 border-ink pb-3">
        <p className="text-xs text-ink-muted">Antara · evaluation report · test split</p>
        <h1 className="mt-1 text-xl font-semibold text-ink">{run ? run.name : "Evaluation report"}</h1>
        <dl className="mt-2 grid gap-x-6 gap-y-1 text-xs text-ink-muted sm:grid-cols-2">
          <div>
            <dt className="inline">Generated: </dt>
            <dd className="inline font-mono">{fmtTime(generated)}</dd>
          </div>
          <div>
            <dt className="inline">Experiment: </dt>
            <dd className="inline font-mono">{data?.experiment ?? "missing"}</dd>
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
                  {run.model ?? "missing"} · {run.train_sensors?.split(",").map(sensorLabel).join(", ") ?? "missing"}
                </dd>
              </div>
              <div>
                <dt className="inline">Served in production: </dt>
                <dd className="inline">{run.run_id === servedRunId ? "yes" : "no"}</dd>
              </div>
              <div>
                <dt className="inline">Code: </dt>
                <dd className="inline font-mono">{lineage?.git_sha ?? "missing (lineage shown only for the served run)"}</dd>
              </div>
            </>
          ) : null}
        </dl>
      </header>

      <ProbeNotice result={res} endpoint="GET /v1/evaluation/runs" label="Evaluation runs" contract="v1" className="border border-rule" />
      {data && !run ? (
        <EmptyState className="border border-rule" fix="open the report from the Evaluation page with a run selected.">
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
              {conclusions(run, baseline, cells).map((c) => (
                <li key={c}>{c}</li>
              ))}
            </ul>
          </section>

          <section aria-labelledby="r-baselines" className="border border-rule">
            <h2 id="r-baselines" className="border-b border-rule px-4 py-2 text-base font-semibold text-ink">
              2. Against the baselines
            </h2>
            <BaselineTable run={run} baseline={baseline} />
          </section>

          <section aria-labelledby="r-matrix" className="border border-rule">
            <h2 id="r-matrix" className="border-b border-rule px-4 py-2 text-base font-semibold text-ink">
              3. Per sensor and gap duration
            </h2>
            {cells.length ? (
              <TableScroll label="Per sensor and gap">
                <table className="w-full text-sm">
                  <caption className="sr-only">SSIM and L1 per sensor and gap, model against the linear blend</caption>
                  <thead>
                    <tr className="border-b border-rule text-left text-xs text-ink-muted">
                      <th scope="col" className="px-3 py-2 font-medium">Sensor</th>
                      <th scope="col" className="px-3 py-2 text-right font-medium">Gap</th>
                      <th scope="col" className="px-3 py-2 text-right font-medium">SSIM model</th>
                      <th scope="col" className="px-3 py-2 text-right font-medium">SSIM blend</th>
                      <th scope="col" className="px-3 py-2 text-right font-medium">L1 K model</th>
                      <th scope="col" className="px-3 py-2 text-right font-medium">L1 K blend</th>
                      <th scope="col" className="px-3 py-2 font-medium">Verdict (SSIM)</th>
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
                            <td className="px-3 py-1.5 text-right tabular">{fmtNum(c.model.ssim, 3)}</td>
                            <td className="px-3 py-1.5 text-right tabular">{c.blend.ssim != null ? fmtNum(c.blend.ssim, 3) : "missing"}</td>
                            <td className="px-3 py-1.5 text-right tabular">{fmtNum(c.model.l1_k, 2)}</td>
                            <td className="px-3 py-1.5 text-right tabular">{c.blend.l1_k != null ? fmtNum(c.blend.l1_k, 2) : "missing"}</td>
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
              <EmptyState>Missing: the run logged no per-sensor, per-gap test metrics.</EmptyState>
            )}
          </section>

          {cells.length ? (
            <section aria-labelledby="r-degradation" className="border border-rule">
              <h2 id="r-degradation" className="border-b border-rule px-4 py-2 text-base font-semibold text-ink">
                4. Degradation with gap duration (SSIM; solid squares model, dashed circles linear blend)
              </h2>
              <div className="grid gap-6 p-4 sm:grid-cols-3">
                {sensors.map((s) => (
                  <DegradationChart key={s} sensor={s} cells={cells} domain={ssimDomain(cells)} />
                ))}
              </div>
            </section>
          ) : null}

          <section aria-labelledby="r-missing">
            <h2 id="r-missing" className="text-base font-semibold text-ink">
              5. Missing figures
            </h2>
            <p className="mt-1 text-ink-muted">
              The evaluation plan (docs/frontend-features.md, Evaluation) asks for these; the pipeline does not produce
              them yet, so they are marked missing rather than estimated:
            </p>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-ink">
              {MISSING_FIGURES.map((m) => (
                <li key={m}>
                  <span className="font-semibold">Missing:</span> {m}
                </li>
              ))}
            </ul>
          </section>

          <footer className="border-t border-rule pt-2 text-xs text-ink-muted">
            Source: MLflow experiment {data?.experiment}, metrics test/*, read through the Antara API at report time.
            Figures are as logged; nothing is interpolated or estimated.
          </footer>
        </>
      ) : null}
    </article>
  );
}
