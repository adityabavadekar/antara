import { Panel } from "@/components/layout/panel";
import type { SensorCoverage } from "@/lib/api";
import { getConfig, getSensorLabel } from "@/lib/config";
import { fmtInt, fmtMinutes, fmtPct, fmtTime } from "@/lib/format";
import { SeriesChart } from "@/features/corpus/components/series-chart";

/** Scene statistics over the sensor's span, with index gaps shaded, and the gap list. */
export async function SensorCoveragePanel({ s }: { s: SensorCoverage }) {
  const sensorLabel = await getSensorLabel();
  const cloudK = (await getConfig())?.cloud_threshold_k;
  const gaps = [...s.gaps].sort((a, b) => b.minutes - a.minutes);
  const series = s.series ?? [];

  return (
    <Panel
      id={`coverage-${s.sensor}`}
      title={sensorLabel(s.sensor)}
      actions={
        <span className="text-xs text-ink-muted tabular">
          {fmtInt(s.frames)} frames · {fmtPct(s.completeness)} complete
        </span>
      }
    >
      <div className="space-y-4 px-4 pb-4">
        {series.length ? (
          <>
            <SeriesChart
              label="Mean brightness temperature"
              points={series.map((p) => ({ t: p.t, v: p.bt_mean_k }))}
              gaps={s.gaps}
              unit=" K"
              digits={1}
            />
            <SeriesChart
              label={`Cloud fraction (BT < ${cloudK} K)`}
              points={series.map((p) => ({
                t: p.t,
                v: p.cloud_fraction_240k === null ? null : p.cloud_fraction_240k * 100,
              }))}
              gaps={s.gaps}
              unit="%"
              digits={0}
              domain={[0, 100]}
            />
            <p className="flex items-center gap-2 text-xs text-ink-muted">
              <span aria-hidden className="inline-block h-3 w-4 bg-error/15" />
              Index gap
            </p>
          </>
        ) : (
          <p className="text-sm text-ink-muted">No per-frame statistics</p>
        )}
      </div>
      <details className="group border-t border-rule">
        <summary className="cursor-pointer px-4 py-2.5 text-sm text-ink hover:bg-page">
          Gaps <span className="text-ink-muted tabular">({gaps.length})</span>
        </summary>
        {gaps.length ? (
          <div className="max-h-72 overflow-auto border-t border-rule">
            <table className="w-full text-sm">
              <caption className="sr-only">Gaps in the {sensorLabel(s.sensor)} index, longest first</caption>
              <thead className="sticky top-0 bg-surface">
                <tr className="border-b border-rule text-left text-xs text-ink-muted">
                  <th scope="col" className="px-4 py-2 font-medium">After</th>
                  <th scope="col" className="px-4 py-2 font-medium">Before</th>
                  <th scope="col" className="px-4 py-2 text-right font-medium">Duration</th>
                  <th scope="col" className="px-4 py-2 text-right font-medium">Missing</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-rule">
                {gaps.map((g) => (
                  <tr key={g.after}>
                    <td className="px-4 py-1.5 font-mono text-xs whitespace-nowrap">{fmtTime(g.after)}</td>
                    <td className="px-4 py-1.5 font-mono text-xs whitespace-nowrap">{fmtTime(g.before)}</td>
                    <td className="px-4 py-1.5 text-right whitespace-nowrap tabular">{fmtMinutes(g.minutes)}</td>
                    <td className="px-4 py-1.5 text-right tabular">{fmtInt(g.missing)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="border-t border-rule px-4 py-2.5 text-sm text-ink-muted">No gaps</p>
        )}
      </details>
    </Panel>
  );
}
