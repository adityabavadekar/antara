import { PageHeader } from "@/components/layout/page-header";
import { ActivityCard } from "@/features/overview/components/activity-card";
import { HealthCard } from "@/features/overview/components/health-card";
import { ModelInProductionCard } from "@/features/overview/components/model-card";
import { MonitoringCard } from "@/features/overview/components/monitoring-card";
import { PipelineCard } from "@/features/overview/components/pipeline-card";
import { QuickActions } from "@/features/overview/components/quick-actions";
import { probe, type CorpusCoverage, type EvaluationRuns, type Links, type ModelInfo } from "@/lib/api";
import { perSensorScores } from "@/lib/model";

// Every card reads the live API, so the page renders per request, never at build time.
export const dynamic = "force-dynamic";

export default async function Page() {
  const [info, links, coverage] = await Promise.all([
    probe<ModelInfo>("/v1/model/info"),
    probe<Links>("/v1/links", { timeoutMs: 3_000 }),
    probe<CorpusCoverage>("/v1/corpus/coverage"),
  ]);
  const mlflow = links.state === "ok" ? links.data.mlflow : null;
  const grafana = links.state === "ok" ? links.data.grafana : null;

  // The scorecard comes from the model card (contract v2) or, on an older API, from the
  // evaluation run that produced the served version.
  let scores = null;
  if (info.state === "ok" && info.data.available !== false && info.data.name) {
    scores = perSensorScores(info.data, null);
    if (!scores && info.data.registry?.run_id) {
      const runs = await probe<EvaluationRuns>("/v1/evaluation/runs");
      scores = perSensorScores(info.data, runs.state === "ok" && runs.data.available ? runs.data : null);
    }
  }

  return (
    <>
      <PageHeader title="Overview" description="Model in production, pipeline state, health, recent activity" />
      <div className="grid gap-4 p-4 sm:p-6 lg:grid-cols-3">
        <ModelInProductionCard info={info} scores={scores} mlflow={mlflow} />
        <HealthCard grafana={grafana} />
        <PipelineCard coverage={coverage} />
        <ActivityCard />
        <QuickActions coverage={coverage} />
        <MonitoringCard />
      </div>
    </>
  );
}
