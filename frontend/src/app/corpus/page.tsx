import { PageHeader } from "@/components/layout/page-header";
import { Panel, Unavailable } from "@/components/layout/panel";
import { CoverageTable } from "@/features/corpus/components/coverage-table";
import { SensorCoveragePanel } from "@/features/corpus/components/sensor-coverage";
import { api, errorMessage, type CorpusCoverage } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function Page() {
  let coverage: CorpusCoverage | null = null;
  let error: string | null = null;
  try {
    coverage = await api<CorpusCoverage>("/v1/corpus/coverage");
  } catch (e) {
    error = errorMessage(e);
  }

  const sensors = coverage?.available ? (coverage.sensors ?? []) : [];

  return (
    <>
      <PageHeader title="Corpus" description="Coverage, gaps, triplet yield, validation state" />
      <div className="space-y-4 p-4 sm:p-6">
        <Panel title="Coverage per sensor" id="coverage-table">
          {error || !coverage ? (
            <Unavailable>Corpus coverage unavailable: {error ?? "no response"}</Unavailable>
          ) : !coverage.available ? (
            <Unavailable>{coverage.reason ?? "Corpus coverage unavailable"}</Unavailable>
          ) : sensors.length ? (
            <>
              <CoverageTable sensors={sensors} />
              <p className="border-t border-rule px-4 py-2.5 text-xs text-ink-muted">
                Frames counts the whole index; local counts frames whose file is present here and can be
                used for inference. A triplet needs t0, the midpoint and t0 + gap all present.
              </p>
            </>
          ) : (
            <Unavailable>The index lists no sensors.</Unavailable>
          )}
        </Panel>
        <div className="grid gap-4 xl:grid-cols-2">
          {sensors.map((s) => (
            <SensorCoveragePanel key={s.sensor} s={s} />
          ))}
        </div>
      </div>
    </>
  );
}
