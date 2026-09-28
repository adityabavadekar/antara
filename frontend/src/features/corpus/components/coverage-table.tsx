import { TableScroll } from "@/components/layout/panel";
import type { SensorCoverage } from "@/lib/api";
import { getConfig, getSensorLabel } from "@/lib/config";
import { fmtInt, fmtMinutes, fmtNum, fmtPct, fmtTime } from "@/lib/format";

const th = "px-3 py-2 font-medium whitespace-nowrap";
const td = "px-3 py-2 whitespace-nowrap";

/** One row per sensor: what the index holds, what is copied locally, and what is missing. */
export async function CoverageTable({ sensors }: { sensors: SensorCoverage[] }) {
  const sensorLabel = await getSensorLabel();
  const cloudK = (await getConfig())?.cloud_threshold_k;
  return (
    <TableScroll label="Coverage per sensor">
      <table className="w-full text-sm">
        <caption className="sr-only">Corpus coverage per sensor</caption>
        <thead>
          <tr className="border-b border-rule text-left text-xs text-ink-muted">
            <th scope="col" className={th}>Sensor</th>
            <th scope="col" className={`${th} text-right`}>Frames</th>
            <th scope="col" className={`${th} text-right`}>Local</th>
            <th scope="col" className={th}>Span (UTC)</th>
            <th scope="col" className={`${th} text-right`}>Completeness</th>
            <th scope="col" className={`${th} text-right`}>Missing</th>
            <th scope="col" className={`${th} text-right`}>Largest gap</th>
            <th scope="col" className={th}>Triplets per gap</th>
            <th scope="col" className={`${th} text-right`}>Mean BT</th>
            <th scope="col" className={`${th} text-right`}>Cloud &lt;{cloudK} K</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-rule">
          {sensors.map((s) => {
            const largest = s.gaps.reduce((m, g) => Math.max(m, g.minutes), 0);
            return (
              <tr key={s.sensor}>
                <th scope="row" className={`${td} text-left font-normal text-ink`}>
                  {sensorLabel(s.sensor)}
                  <span className="block text-xs text-ink-muted">{s.cadence_min} min cadence</span>
                </th>
                <td className={`${td} text-right tabular`}>{fmtInt(s.frames)}</td>
                <td className={`${td} text-right tabular`}>{fmtInt(s.frames_local)}</td>
                <td className={`${td} font-mono text-xs`}>
                  {fmtTime(s.first)}
                  <span className="block text-ink-muted">
                    to {fmtTime(s.last)} · {fmtNum(s.span_hours, 1)} h
                  </span>
                </td>
                <td className={`${td} text-right tabular`}>{fmtPct(s.completeness)}</td>
                <td className={`${td} text-right tabular`}>
                  {fmtInt(s.missing_frames)}
                  <span className="block text-xs text-ink-muted">of {fmtInt(s.expected_frames)}</span>
                </td>
                <td className={`${td} text-right tabular`}>
                  {largest ? fmtMinutes(largest) : "none"}
                  <span className="block text-xs text-ink-muted">{s.gaps.length} gaps</span>
                </td>
                <td className={td}>
                  <TripletCounts counts={s.triplets_by_gap} />
                </td>
                <td className={`${td} text-right tabular`}>
                  {s.bt_mean_k != null ? `${fmtNum(s.bt_mean_k, 1)} K` : "-"}
                </td>
                <td className={`${td} text-right tabular`}>{fmtPct(s.cloud_fraction_240k)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </TableScroll>
  );
}

function TripletCounts({ counts }: { counts: Record<string, number> }) {
  const entries = Object.entries(counts ?? {}).sort((a, b) => Number(a[0]) - Number(b[0]));
  if (!entries.length) return <span className="text-ink-muted">none</span>;
  return (
    <dl className="flex gap-3 text-xs">
      {entries.map(([gap, n]) => (
        <div key={gap} className="text-center">
          <dt className="text-ink-muted">{gap} min</dt>
          <dd className={n ? "text-ink tabular" : "text-ink-muted tabular"}>{fmtInt(n)}</dd>
        </div>
      ))}
    </dl>
  );
}
