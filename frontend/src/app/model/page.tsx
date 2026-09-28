import { ExternalLink } from "@/components/layout/external-link";
import { PageHeader } from "@/components/layout/page-header";
import { Panel, ProbeNotice } from "@/components/layout/panel";
import { GovernanceCard } from "@/features/model/components/governance-card";
import { LineagePanel, ModelCardPanel, ServingPanel, VersionsPanel } from "@/features/model/components/model-sections";
import { mlflowModelVersionLink, mlflowRunLink, probe, type EvaluationRuns, type Links, type ModelInfo } from "@/lib/api";
import { perSensorScores } from "@/lib/model";

export const dynamic = "force-dynamic";

export default async function Page() {
  const [info, links] = await Promise.all([
    probe<ModelInfo>("/v1/model/info"),
    probe<Links>("/v1/links", { timeoutMs: 3_000 }),
  ]);
  const l = links.state === "ok" ? links.data : null;
  const mlflow = l?.mlflow ?? null;
  const data = info.state === "ok" && info.data.available !== false && info.data.name ? info.data : null;

  let scores = data ? perSensorScores(data, null) : null;
  if (data && !scores && data.registry?.run_id) {
    const runs = await probe<EvaluationRuns>("/v1/evaluation/runs");
    scores = perSensorScores(data, runs.state === "ok" && runs.data.available ? runs.data : null);
  }
  const reg = data?.registry ?? null;

  return (
    <>
      <PageHeader
        title="Model"
        description="Governance: model card, promotion history, lineage"
        actions={
          data && reg ? (
            <>
              <ExternalLink
                href={data.mlflow_run_url ?? mlflowRunLink(mlflow, reg.run_id)}
                missing="MLflow URL not configured"
                className="border border-rule bg-surface px-3 py-1.5 text-sm"
              >
                Source run in MLflow
              </ExternalLink>
              <ExternalLink
                href={data.mlflow_model_url ?? mlflowModelVersionLink(mlflow, data.name, reg.version)}
                missing="MLflow URL not configured"
                className="border border-rule bg-surface px-3 py-1.5 text-sm"
              >
                Version v{reg.version} in MLflow
              </ExternalLink>
            </>
          ) : null
        }
      />
      <div className="space-y-4 p-4 sm:p-6">
        {!data ? (
          <Panel title="Model card" id="model-card">
            <ProbeNotice result={info} endpoint="GET /v1/model/info" label="Model info" contract="v1" />
            {info.state === "ok" && info.data.available !== false && !info.data.name ? (
              <ProbeNotice
                result={{ state: "error", message: "the response did not match the contract (no model name)" }}
                endpoint="GET /v1/model/info"
                label="Model info"
              />
            ) : null}
          </Panel>
        ) : (
          <>
            <div className="grid gap-4 lg:grid-cols-[3fr_2fr]">
              <GovernanceCard info={data} scores={scores} />
              <div className="space-y-4">
                <ModelCardPanel info={data} mlflow={mlflow} />
                <ServingPanel info={data} />
                <LineagePanel lineage={data.lineage} reason={data.registry_reason ?? null} repo={l?.repo ?? null} />
              </div>
            </div>
            <VersionsPanel versions={data.versions ?? []} alias={data.alias} name={data.name} mlflow={mlflow} />
          </>
        )}
      </div>
    </>
  );
}
