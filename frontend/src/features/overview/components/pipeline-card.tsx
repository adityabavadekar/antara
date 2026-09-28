import Link from "next/link";

import { EmptyState, Panel, ProbeNotice, TableScroll } from "@/components/layout/panel";
import { Status } from "@/components/layout/status";
import type { CorpusCoverage, Probe } from "@/lib/api";
import { getSensorLabel } from "@/lib/config";
import { fmtInt, fmtPct, fmtTime } from "@/lib/format";

/** DAG schedules live in Airflow, which the API does not read, so they are marked missing. */
export async function PipelineCard({ coverage, className }: { coverage: Probe<CorpusCoverage>; className?: string }) {
  const sensorLabel = await getSensorLabel();
  const data = coverage.state === "ok" && coverage.data.available !== false ? coverage.data : null;
  const sensors = data?.sensors ?? [];

  return (
    <Panel
      title="Pipeline"
      id="overview-pipeline"
      className={className}
      actions={
        <Link href="/corpus" className="text-sm text-primary hover:underline">
          Corpus
        </Link>
      }
    >
      <ProbeNotice result={coverage} endpoint="GET /v1/corpus/coverage" label="Corpus index" contract="v1" />
      {data ? (
        <>
          {sensors.length ? (
            <TableScroll label="Frames per sensor">
              <table className="w-full border-t text-sm">
                <caption className="sr-only">Frames and freshness per sensor</caption>
                <thead>
                  <tr className="border-b border-rule text-left text-xs text-ink-muted">
                    <th scope="col" className="px-4 py-2 font-medium">Sensor</th>
                    <th scope="col" className="px-4 py-2 text-right font-medium">Frames</th>
                    <th scope="col" className="px-4 py-2 font-medium">Newest frame</th>
                    <th scope="col" className="px-4 py-2 font-medium">Coverage</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-rule">
                  {sensors.map((s) => (
                    <tr key={s.sensor}>
                      <th scope="row" className="px-4 py-2 text-left font-normal whitespace-nowrap">
                        {sensorLabel(s.sensor)}
                      </th>
                      <td className="px-4 py-2 text-right tabular">{fmtInt(s.frames)}</td>
                      <td className="px-4 py-2 font-mono text-xs whitespace-nowrap">{fmtTime(s.last)}</td>
                      <td className="px-4 py-2">
                        {!s.frames ? (
                          <Status tone="bad">No frames</Status>
                        ) : (s.completeness ?? 0) >= 0.98 ? (
                          <Status tone="good">{fmtPct(s.completeness)} complete</Status>
                        ) : (
                          <Status tone="warn">
                            {fmtPct(s.completeness)} · {s.gaps.length} gaps
                          </Status>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableScroll>
          ) : (
            <EmptyState>No sensors indexed</EmptyState>
          )}
        </>
      ) : null}
    </Panel>
  );
}
