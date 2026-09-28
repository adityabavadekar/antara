import Link from "next/link";

import { EmptyState, Panel, ProbeNotice, TableScroll } from "@/components/layout/panel";
import { Stat, StatGrid } from "@/components/layout/stat";
import { Status } from "@/components/layout/status";
import type { CorpusCoverage, Probe } from "@/lib/api";
import { fmtInt, fmtPct, fmtTime, sensorLabel } from "@/lib/format";

/** Corpus size and freshness per sensor. DAG schedules live in Airflow, which the API does not
 *  read, so that half is marked missing rather than guessed. */
export function PipelineCard({ coverage }: { coverage: Probe<CorpusCoverage> }) {
  const data = coverage.state === "ok" && coverage.data.available !== false ? coverage.data : null;
  const sensors = data?.sensors ?? [];
  const total = sensors.reduce((n, s) => n + (s.frames ?? 0), 0);
  const local = sensors.reduce((n, s) => n + (s.frames_local ?? 0), 0);
  const newest = sensors.map((s) => s.last).filter((t): t is string => Boolean(t)).sort().at(-1) ?? null;

  return (
    <Panel
      title="Pipeline"
      id="overview-pipeline"
      actions={
        <Link href="/corpus" className="text-xs text-primary hover:underline">
          Corpus detail
        </Link>
      }
    >
      <ProbeNotice result={coverage} endpoint="GET /v1/corpus/coverage" label="Corpus index" contract="v1" />
      {data ? (
        <>
          <StatGrid className="grid-cols-3 border-b border-rule">
            <Stat label="Frames indexed" value={fmtInt(total)} hint={`${sensors.length} sensors`} />
            <Stat label="Frames local" value={fmtInt(local)} hint="usable for inference" />
            <Stat label="Newest frame" value={<span className="font-mono text-sm">{fmtTime(newest)}</span>} />
          </StatGrid>
          {sensors.length ? (
            <TableScroll label="Frames per sensor">
              <table className="w-full text-sm">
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
            <EmptyState fix="run the ingest DAG (or task ingest) to build frames/<sensor>/index.csv.">
              The index lists no sensors.
            </EmptyState>
          )}
        </>
      ) : null}
      <EmptyState className="border-t border-rule">
        DAG last run, next schedule and failures: not shown. The API does not read Airflow yet; open the
        Airflow UI for DAG state.
      </EmptyState>
    </Panel>
  );
}
