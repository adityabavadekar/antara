import { EmptyState, Panel, ProbeNotice } from "@/components/layout/panel";
import { Findings } from "@/components/findings";
import { defaultRunId } from "@/features/evaluation/analysis";
import { RunBreakdown } from "@/features/evaluation/components/run-breakdown";
import { RunsTable } from "@/features/evaluation/components/runs-table";
import { probe, type EvalRun, type EvaluationRuns, type Insights, type Links, type ModelInfo } from "@/lib/api";
import { getConfig, summaryMetrics } from "@/lib/config";
import { firstParam, listParam, type SearchParams } from "@/lib/url-state";

export const dynamic = "force-dynamic";

const bySsim = (a: EvalRun, b: EvalRun) => (b.test?.ssim_mean ?? -Infinity) - (a.test?.ssim_mean ?? -Infinity);

export default async function Page({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const sp = await searchParams;
  const [cfg, res, info, links, insights] = await Promise.all([
    getConfig(),
    probe<EvaluationRuns>("/v1/evaluation/runs", { timeoutMs: 15_000 }),
    probe<ModelInfo>("/v1/model/info"),
    probe<Links>("/v1/links", { timeoutMs: 3_000 }),
    probe<Insights>("/v1/insights"),
  ]);

  const data = res.state === "ok" && res.data.available !== false ? res.data : null;
  const baseline = data?.baseline ?? null;
  // The baseline may or may not also appear in `runs`; list it once.
  const runs = data
    ? [...(data.runs ?? []).filter((r) => r.run_id !== baseline?.run_id), ...(baseline ? [baseline] : [])].sort(bySsim)
    : [];
  const servedRunId = info.state === "ok" ? (info.data.registry?.run_id ?? null) : null;
  const mlflow = links.state === "ok" ? links.data.mlflow : null;
  const run = firstParam(sp, "run") ?? defaultRunId(runs, baseline, servedRunId);
  if (!cfg) return null; // the root layout shows the config notice

  return (
    <>
      <div className="space-y-4 p-4 sm:p-6">
        <Findings items={insights.state === "ok" ? insights.data.model : null} title={insights.state === "ok" && insights.data.run_name ? `Findings for ${insights.data.run_name} (served)` : "Findings"} />
        {data && runs.length ? (
          <Panel title="Run breakdown" id="eval-breakdown">
            <RunBreakdown
              runs={runs}
              baseline={baseline}
              initialRun={run}
              initialMetric={firstParam(sp, "metric")}
              initialSensors={listParam(sp, "sensors")}
            />
          </Panel>
        ) : null}
        <Panel
          title="Finished runs"
          id="eval-runs"
          description={data?.experiment ? `Test split, experiment ${data.experiment}` : undefined}
        >
          <ProbeNotice result={res} endpoint="GET /v1/evaluation/runs" label="Evaluation runs" contract="v1" />
          {data ? (
            runs.length ? (
              <RunsTable
                runs={runs}
                metrics={summaryMetrics(cfg)}
                baselineId={baseline?.run_id ?? null} servedRunId={servedRunId} mlflow={mlflow} />
            ) : (
              <EmptyState>No finished runs with test metrics</EmptyState>
            )
          ) : null}
        </Panel>
      </div>
    </>
  );
}
