import { EmptyState, Panel, ProbeNotice } from "@/components/layout/panel";
import { Findings } from "@/components/findings";
import { SensorFilteredPanels } from "@/components/layout/sensor-filter";
import { BtReference } from "@/features/corpus/components/bt-reference";
import { CoverageTable } from "@/features/corpus/components/coverage-table";
import { SensorCoveragePanel } from "@/features/corpus/components/sensor-coverage";
import { TripletSplits } from "@/features/corpus/components/triplet-splits";
import { ValidationTable } from "@/features/corpus/components/validation-table";
import { probe, type CorpusCoverage, type Insights, type ModelInfo, type MonitoringStatus } from "@/lib/api";
import { tripletSplitCounts } from "@/lib/model";
import { listParam, type SearchParams } from "@/lib/url-state";

export const dynamic = "force-dynamic";

export default async function Page({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const sp = await searchParams;
  const [coverage, monitoring, info, insights] = await Promise.all([
    probe<CorpusCoverage>("/v1/corpus/coverage"),
    probe<MonitoringStatus>("/v1/monitoring/status"),
    probe<ModelInfo>("/v1/model/info"),
    probe<Insights>("/v1/insights"),
  ]);

  const cov = coverage.state === "ok" && coverage.data.available !== false ? coverage.data : null;
  const sensors = cov?.sensors ?? [];
  const mon = monitoring.state === "ok" ? monitoring.data : null;
  const reg = info.state === "ok" ? info.data.registry : null;
  const splits = tripletSplitCounts(reg?.params);

  return (
    <>
      <div className="space-y-4 p-4 sm:p-6">
        <Findings items={insights.state === "ok" ? insights.data.corpus : null} />
        <Panel title="Inventory" id="corpus-inventory">
          <ProbeNotice result={coverage} endpoint="GET /v1/corpus/coverage" label="Corpus coverage" contract="v1" />
          {cov ? (
            sensors.length ? (
              <CoverageTable sensors={sensors} />
            ) : (
              <EmptyState>No sensors indexed</EmptyState>
            )
          ) : null}
        </Panel>

        {sensors.length ? (
          <>
            <section aria-labelledby="corpus-coverage-heading" className="space-y-3">
              <h2 id="corpus-coverage-heading" className="text-lg font-semibold tracking-tight">
                Coverage over time
              </h2>
              <SensorFilteredPanels
                sensors={sensors.map((s) => s.sensor)}
                initial={listParam(sp, "sensors")}
                className="grid gap-4 xl:grid-cols-2"
                panels={sensors.map((s) => ({ sensor: s.sensor, node: <SensorCoveragePanel s={s} /> }))}
              />
            </section>

            <Panel title="Validation" id="corpus-validation">
              <ValidationTable sensors={sensors} />
            </Panel>
          </>
        ) : null}

        <Panel title="Brightness temperature and drift reference" id="corpus-bt">
          <ProbeNotice result={monitoring} endpoint="GET /v1/monitoring/status" label="Drift references" contract="v1" />
          {mon?.sensors?.some((s) => s.reference) ? (
            <BtReference sensors={mon.sensors} />
          ) : mon ? (
            <EmptyState>No drift reference</EmptyState>
          ) : null}
        </Panel>

        {sensors.length ? (
          <Panel title="Triplets per gap and split" id="corpus-triplets" description={reg?.run_name ? `Splits from run ${reg.run_name}` : undefined}>
            <TripletSplits sensors={sensors} splits={splits} />
          </Panel>
        ) : null}
      </div>
    </>
  );
}
