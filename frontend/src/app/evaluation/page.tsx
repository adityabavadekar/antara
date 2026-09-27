import { PageHeader } from "@/components/layout/page-header";
import { Panel, Unavailable } from "@/components/layout/panel";
import { RunBreakdown } from "@/features/evaluation/components/run-breakdown";
import { RunsTable } from "@/features/evaluation/components/runs-table";
import { api, errorMessage, type EvalRun, type EvaluationRuns } from "@/lib/api";

export const dynamic = "force-dynamic";

const bySsim = (a: EvalRun, b: EvalRun) =>
  (b.test?.ssim_mean ?? -Infinity) - (a.test?.ssim_mean ?? -Infinity);

export default async function Page() {
  let res: EvaluationRuns | null = null;
  let error: string | null = null;
  try {
    res = await api<EvaluationRuns>("/v1/evaluation/runs");
  } catch (e) {
    error = errorMessage(e);
  }

  const baseline = res?.baseline ?? null;
  // The baseline may or may not also appear in `runs`; list it once.
  const runs = res?.available
    ? [
        ...(res.runs ?? []).filter((r) => r.run_id !== baseline?.run_id),
        ...(baseline ? [baseline] : []),
      ].sort(bySsim)
    : [];

  const failure = error
    ? `Evaluation runs unavailable: ${error}`
    : !res
      ? "Evaluation runs unavailable: no response"
      : !res.available
        ? (res.reason ?? "Evaluation runs unavailable")
        : !runs.length
          ? `No finished runs with test metrics in experiment "${res.experiment}".`
          : null;

  return (
    <>
      <PageHeader title="Evaluation" description="Metrics per sensor, regime and gap duration" />
      <div className="space-y-4 p-4 sm:p-6">
        <Panel
          title="Run comparison, test split"
          id="eval-runs"
          actions={res?.experiment ? <span className="font-mono text-xs text-ink-muted">experiment {res.experiment}</span> : null}
        >
          {failure ? <Unavailable>{failure}</Unavailable> : <RunsTable runs={runs} baselineId={baseline?.run_id ?? null} />}
        </Panel>
        {!failure ? (
          <Panel title="Per sensor and gap, against the linear blend" id="eval-breakdown">
            <RunBreakdown runs={runs} baseline={baseline} />
          </Panel>
        ) : null}
      </div>
    </>
  );
}
