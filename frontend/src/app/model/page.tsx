import { Activity, Crosshair, Gauge, Layers, Tag, Waves } from "lucide-react";

import { PageHeader } from "@/components/layout/page-header";

import { Panel, ProbeNotice } from "@/components/layout/panel";
import { StatCard } from "@/components/layout/stat";
import { Button } from "@/components/ui/button";
import { ExplainTab } from "@/features/model/components/explain-tab";
import { ModelTabs } from "@/features/model/components/model-tabs";
import { CardTab, HistoryTab, LineageTab, OverviewTab, PerformanceTab } from "@/features/model/components/model-view";
import {
  mlflowModelVersionLink,
  mlflowRunLink,
  probe,
  type Attribution,
  type EvaluationRuns,
  type Links,
  type ModelInfo,
} from "@/lib/api";
import { getConfig, summaryMetrics } from "@/lib/config";
import { fmtNum } from "@/lib/format";
import { perSensorScores } from "@/lib/model";
import { firstParam, type SearchParams } from "@/lib/url-state";

export const dynamic = "force-dynamic";

const STAT_ICONS = [Activity, Gauge, Waves, Crosshair];

export default async function Page({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const sp = await searchParams;
  const [cfg, info, links, xai] = await Promise.all([
    getConfig(),
    probe<ModelInfo>("/v1/model/info"),
    probe<Links>("/v1/links", { timeoutMs: 3_000 }),
    probe<Attribution>("/v1/explain/attribution"),
  ]);
  if (!cfg) return null; // the root layout shows the config notice
  const l = links.state === "ok" ? links.data : null;
  const mlflow = l?.mlflow ?? null;
  const data = info.state === "ok" && info.data.available !== false && info.data.name ? info.data : null;

  let scores = data ? perSensorScores(data, null) : null;
  if (data && !scores && data.registry?.run_id) {
    const runs = await probe<EvaluationRuns>("/v1/evaluation/runs");
    scores = perSensorScores(data, runs.state === "ok" && runs.data.available ? runs.data : null);
  }
  const reg = data?.registry ?? null;
  const m = reg?.metrics ?? {};
  const runUrl = data && reg ? (data.mlflow_run_url ?? mlflowRunLink(mlflow, reg.run_id)) : null;
  const versionUrl = data && reg ? (data.mlflow_model_url ?? mlflowModelVersionLink(mlflow, data.name, reg.version)) : null;

  return (
    <>
      <PageHeader
        title="Model"
        description={data ? `${data.name}@${data.alias}` : "Served model"}
        actions={
          <>
            {runUrl ? (
              <Button variant="outline" size="sm" asChild>
                <a href={runUrl} target="_blank" rel="noreferrer">
                  MLflow run<span className="sr-only"> (opens in a new tab)</span>
                </a>
              </Button>
            ) : null}
            {versionUrl ? (
              <Button size="sm" asChild>
                <a href={versionUrl} target="_blank" rel="noreferrer">
                  MLflow version<span className="sr-only"> (opens in a new tab)</span>
                </a>
              </Button>
            ) : null}
          </>
        }
      />
      <div className="space-y-4 p-4 sm:p-6">
        
        {!data ? (
          <Panel title="Model" id="model-none">
            <ProbeNotice result={info} endpoint="GET /v1/model/info" label="Model info" contract="v1" />
            {info.state === "ok" && info.data.available !== false && !info.data.name ? (
              <ProbeNotice result={{ state: "error", message: "no model name" }} endpoint="GET /v1/model/info" label="Model info" />
            ) : null}
          </Panel>
        ) : (
          <>
            <dl className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
              <StatCard label="Version" value={reg ? `v${reg.version}` : "-"} icon={Layers} />
              <StatCard label="Alias" value={data.alias} icon={Tag} />
              {summaryMetrics(cfg).map((s, i) => (
                <StatCard
                  key={s.key}
                  label={s.label}
                  value={fmtNum(m[`test/${s.key}_mean`], s.digits)}
                  unit={s.unit || undefined}
                  hint={s.higher_is_better ? "Higher is better" : "Lower is better"}
                  icon={STAT_ICONS[i % STAT_ICONS.length]}
                />
              ))}
            </dl>
            <ModelTabs
              initial={firstParam(sp, "tab")}
              tabs={[
                { value: "overview", label: "Overview", content: <OverviewTab info={data} mlflow={mlflow} /> },
                { value: "card", label: "Model card", content: <CardTab card={data.card} /> },
                { value: "performance", label: "Performance", content: <PerformanceTab scores={scores} /> },
                {
                  value: "lineage",
                  label: "Lineage",
                  content: <LineageTab lineage={data.lineage} reason={data.registry_reason ?? null} repo={l?.repo ?? null} reg={reg} />,
                },
                { value: "explain", label: "Explainability", content: <ExplainTab result={xai} /> },
                { value: "history", label: "History", content: <HistoryTab info={data} mlflow={mlflow} /> },
              ]}
            />
          </>
        )}
      </div>
    </>
  );
}
