import { PageHeader } from "@/components/layout/page-header";
import { EmptyState, Panel, ProbeNotice } from "@/components/layout/panel";
import { SensorFilteredPanels } from "@/components/layout/sensor-filter";
import { BtReference } from "@/features/corpus/components/bt-reference";
import { CoverageTable } from "@/features/corpus/components/coverage-table";
import { SensorCoveragePanel } from "@/features/corpus/components/sensor-coverage";
import { TripletSplits } from "@/features/corpus/components/triplet-splits";
import { ValidationTable } from "@/features/corpus/components/validation-table";
import { probe, type CorpusCoverage, type ModelInfo, type MonitoringStatus } from "@/lib/api";
import { tripletSplitCounts } from "@/lib/model";
import { listParam, type SearchParams } from "@/lib/url-state";

export const dynamic = "force-dynamic";

export default async function Page({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const sp = await searchParams;
  const [coverage, monitoring, info] = await Promise.all([
    probe<CorpusCoverage>("/v1/corpus/coverage"),
    probe<MonitoringStatus>("/v1/monitoring/status"),
    probe<ModelInfo>("/v1/model/info"),
  ]);

  const cov = coverage.state === "ok" && coverage.data.available !== false ? coverage.data : null;
  const sensors = cov?.sensors ?? [];
  const mon = monitoring.state === "ok" ? monitoring.data : null;
  const reg = info.state === "ok" ? info.data.registry : null;
  const splits = tripletSplitCounts(reg?.params);

  return (
    <>
      <PageHeader title="Corpus" description="Inventory, coverage over time, validation, drift reference, triplet yield" />
      <div className="space-y-4 p-4 sm:p-6">
        <Panel title="Inventory per sensor" id="corpus-inventory">
          <ProbeNotice result={coverage} endpoint="GET /v1/corpus/coverage" label="Corpus coverage" contract="v1" />
          {cov ? (
            sensors.length ? (
              <>
                <CoverageTable sensors={sensors} />
                <p className="border-t border-rule px-4 py-2.5 text-xs text-ink-muted">
                  Frames counts the whole index; local counts frames whose file is present here and can be used for
                  inference. Event windows, total size on disk and the DVC revision are not exposed by the API yet:
                  see <span className="font-mono">dvc.lock</span> for the data version.
                </p>
              </>
            ) : (
              <EmptyState fix="run the ingest DAG (or task ingest) so frames/<sensor>/index.csv exists.">
                The index lists no sensors.
              </EmptyState>
            )
          ) : null}
        </Panel>

        {sensors.length ? (
          <>
            <section aria-labelledby="corpus-coverage-heading" className="space-y-3">
              <h2 id="corpus-coverage-heading" className="text-sm font-semibold text-ink">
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
              <EmptyState className="border-t border-rule">
                Quarantined granules and their reasons: not shown. Ingest validation writes them in the Airflow
                run log, which the API does not expose yet.
              </EmptyState>
            </Panel>
          </>
        ) : null}

        <Panel title="Brightness temperature against the drift reference" id="corpus-bt">
          <ProbeNotice result={monitoring} endpoint="GET /v1/monitoring/status" label="Drift references" contract="v1" />
          {mon?.sensors?.some((s) => s.reference) ? (
            <BtReference sensors={mon.sensors} />
          ) : mon ? (
            <EmptyState fix="build frames/<sensor>/index.csv; the reference is computed from it.">
              No sensor has a drift reference.
            </EmptyState>
          ) : null}
          <p className="border-t border-rule px-4 py-2.5 text-xs text-ink-muted">
            Summary statistics only: the API exposes the reference as moments, not as the 64-bin histogram the PSI
            test uses.
          </p>
        </Panel>

        {sensors.length ? (
          <Panel title="Triplets per gap duration and split" id="corpus-triplets">
            <TripletSplits sensors={sensors} splits={splits} runName={reg?.run_name ?? null} />
          </Panel>
        ) : null}
      </div>
    </>
  );
}
