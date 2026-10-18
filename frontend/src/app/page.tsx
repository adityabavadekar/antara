import { Activity, Database, HardDrive, Layers } from "lucide-react";

import { StatCard } from "@/components/layout/stat";
import { Findings } from "@/components/findings";
import { ActivityCard } from "@/features/overview/components/activity-card";
import { HealthCard } from "@/features/overview/components/health-card";
import { ModelInProductionCard } from "@/features/overview/components/model-card";
import { MonitoringCard } from "@/features/overview/components/monitoring-card";
import { OverviewPlots } from "@/features/overview/components/overview-plots";
import { PipelineCard } from "@/features/overview/components/pipeline-card";
import { QuickActions } from "@/features/overview/components/quick-actions";
import { StormWatchCard } from "@/features/overview/components/storm-watch-card";
import { probe, type CorpusCoverage, type EvaluationRuns, type Insights, type Links, type ModelInfo } from "@/lib/api";
import { getMetricSpecs } from "@/lib/config";
import { fmtInt, fmtNum, fmtTime } from "@/lib/format";
import { perSensorScores } from "@/lib/model";

// Every card reads the live API, so the page renders per request, never at build time.
export const dynamic = "force-dynamic";

export default async function Page() {
  const [info, links, coverage, insights] = await Promise.all([
    probe<ModelInfo>("/v1/model/info"),
    probe<Links>("/v1/links", { timeoutMs: 3_000 }),
    probe<CorpusCoverage>("/v1/corpus/coverage"),
    probe<Insights>("/v1/insights"),
  ]);
  const ins = insights.state === "ok" ? insights.data : null;
  const mlflow = links.state === "ok" ? links.data.mlflow : null;
  const grafana = links.state === "ok" ? links.data.grafana : null;

  // Model card on contract v2; on an older API, the eval run behind the served version.
  let scores = null;
  const model = info.state === "ok" && info.data.available !== false && info.data.name ? info.data : null;
  if (model) {
    scores = perSensorScores(model, null);
    if (!scores && model.registry?.run_id) {
      const runs = await probe<EvaluationRuns>("/v1/evaluation/runs");
      scores = perSensorScores(model, runs.state === "ok" && runs.data.available ? runs.data : null);
    }
  }

  const reg = model?.registry ?? null;
  const cov = coverage.state === "ok" && coverage.data.available !== false ? coverage.data.sensors ?? [] : null;
  const total = cov?.reduce((n, s) => n + (s.frames ?? 0), 0) ?? null;
  const local = cov?.reduce((n, s) => n + (s.frames_local ?? 0), 0) ?? null;
  const newest = cov?.map((s) => s.last).filter((t): t is string => Boolean(t)).sort().at(-1) ?? null;
  const floor = model?.card?.promotion_floor?.min_value ?? null;
  const ssim = reg?.metrics?.["test/ssim_mean"];
  const [ssimSpec, l1Spec] = await getMetricSpecs("ssim", "l1_k");

  return (
    <>
      <div className="space-y-4 p-4 sm:p-6">
        <Findings items={ins ? [...ins.model.slice(0, 3), ...ins.corpus.filter((i) => i.tone === "warn")] : null} title={ins?.run_name ? `Findings for ${ins.run_name}` : "Findings"} />
        <dl className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <StatCard
            label="Served model"
            value={reg ? `v${reg.version}` : "-"}
            hint={model ? `${model.name}@${model.alias}` : "Unavailable"}
            icon={Layers}
          />
          <StatCard
            label={`Test ${ssimSpec.label}`}
            value={fmtNum(ssim, ssimSpec.digits)}
            hint={
              floor != null
                ? `Floor ${fmtNum(floor, ssimSpec.digits)}`
                : `${l1Spec.label} ${fmtNum(reg?.metrics?.["test/l1_k_mean"], l1Spec.digits)} ${l1Spec.unit}`.trim()
            }
            icon={Activity}
          />
          <StatCard
            label="Frames indexed"
            value={fmtInt(total)}
            hint={cov ? `${cov.length} sensors` : "Unavailable"}
            icon={Database}
          />
          <StatCard label="Frames on disk" value={fmtInt(local)} hint={newest ? `Newest ${fmtTime(newest)}` : undefined} icon={HardDrive} />
        </dl>
        <StormWatchCard />
        <OverviewPlots info={model} coverage={coverage.state === "ok" ? coverage.data : null} />
        <div className="grid gap-4 lg:grid-cols-7">
          <ModelInProductionCard info={info} scores={scores} mlflow={mlflow} />
          <HealthCard grafana={grafana} className="lg:col-span-3" />
          <PipelineCard coverage={coverage} className="lg:col-span-4" />
          <ActivityCard className="lg:col-span-3" />
          <QuickActions coverage={coverage} className="lg:col-span-7" />
          <MonitoringCard className="lg:col-span-7" />
        </div>
      </div>
    </>
  );
}
