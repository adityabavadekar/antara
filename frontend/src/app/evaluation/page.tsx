import { PageHeader } from "@/components/layout/page-header";
import { EmptyState, Panel, ProbeNotice } from "@/components/layout/panel";
import { defaultRunId } from "@/features/evaluation/analysis";
import { RunBreakdown } from "@/features/evaluation/components/run-breakdown";
import { RunsTable } from "@/features/evaluation/components/runs-table";
import { probe, type EvalRun, type EvaluationRuns, type Links, type ModelInfo } from "@/lib/api";
import { firstParam, listParam, type SearchParams } from "@/lib/url-state";

export const dynamic = "force-dynamic";

const bySsim = (a: EvalRun, b: EvalRun) => (b.test?.ssim_mean ?? -Infinity) - (a.test?.ssim_mean ?? -Infinity);

export default async function Page({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const sp = await searchParams;
  const [res, info, links] = await Promise.all([
    probe<EvaluationRuns>("/v1/evaluation/runs", { timeoutMs: 15_000 }),
    probe<ModelInfo>("/v1/model/info"),
    probe<Links>("/v1/links", { timeoutMs: 3_000 }),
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

  return (
    <>
      <PageHeader title="Evaluation" description="How good it is and where it fails: per sensor, per gap, against baselines" />
      <div className="space-y-4 p-4 sm:p-6">
        {data && runs.length ? (
          <Panel title="Fairness breakdown" id="eval-breakdown">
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
          title="Finished runs, test split"
          id="eval-runs"
          actions={data?.experiment ? <span className="font-mono text-xs text-ink-muted">experiment {data.experiment}</span> : null}
        >
          <ProbeNotice result={res} endpoint="GET /v1/evaluation/runs" label="Evaluation runs" contract="v1" />
          {data ? (
            runs.length ? (
              <RunsTable runs={runs} baselineId={baseline?.run_id ?? null} servedRunId={servedRunId} mlflow={mlflow} />
            ) : (
              <EmptyState fix="finish a training run with test evaluation (task train) so MLflow logs test/* metrics.">
                No finished runs with test metrics in experiment &quot;{data.experiment}&quot;.
              </EmptyState>
            )
          ) : null}
          <p className="border-t border-rule px-4 py-2 text-xs text-ink-muted">
            Summary only: run history, curves and artifacts stay in MLflow.
          </p>
        </Panel>
      </div>
    </>
  );
}
