import { TableScroll } from "@/components/layout/panel";
import { Status } from "@/components/layout/status";
import type { SensorCoverage } from "@/lib/api";
import { fmtMinutes, fmtPct, sensorLabel } from "@/lib/format";

/** Checks the index supports per sensor: cadence completeness, gaps, NaN share and whether
 *  any frame is present locally. Each check is a status with icon, text and colour. */
export function ValidationTable({ sensors }: { sensors: SensorCoverage[] }) {
  return (
    <TableScroll label="Validation per sensor">
      <table className="w-full text-sm">
        <caption className="sr-only">Validation checks per sensor</caption>
        <thead>
          <tr className="border-b border-rule text-left text-xs text-ink-muted">
            <th scope="col" className="px-4 py-2 font-medium">Sensor</th>
            <th scope="col" className="px-4 py-2 font-medium">Cadence completeness</th>
            <th scope="col" className="px-4 py-2 font-medium">Gaps</th>
            <th scope="col" className="px-4 py-2 font-medium">NaN pixels</th>
            <th scope="col" className="px-4 py-2 font-medium">Local files</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-rule">
          {sensors.map((s) => {
            const largest = s.gaps.reduce((m, g) => Math.max(m, g.minutes), 0);
            const c = s.completeness;
            return (
              <tr key={s.sensor}>
                <th scope="row" className="px-4 py-2 text-left font-normal whitespace-nowrap">
                  {sensorLabel(s.sensor)}
                </th>
                <td className="px-4 py-2">
                  {c == null ? (
                    <Status tone="neutral">Not computed</Status>
                  ) : c >= 0.98 ? (
                    <Status tone="good">{fmtPct(c)} of expected</Status>
                  ) : c >= 0.9 ? (
                    <Status tone="warn">{fmtPct(c)} of expected</Status>
                  ) : (
                    <Status tone="bad">{fmtPct(c)} of expected</Status>
                  )}
                </td>
                <td className="px-4 py-2">
                  {s.gaps.length === 0 ? (
                    <Status tone="good">None</Status>
                  ) : (
                    <Status tone={largest > 4 * s.cadence_min ? "bad" : "warn"}>
                      {s.gaps.length}, largest {fmtMinutes(largest)}
                    </Status>
                  )}
                </td>
                <td className="px-4 py-2">
                  {s.nan_fraction == null ? (
                    <Status tone="neutral">Not recorded</Status>
                  ) : s.nan_fraction > 0.05 ? (
                    <Status tone="warn">{fmtPct(s.nan_fraction)}</Status>
                  ) : (
                    <Status tone="good">{fmtPct(s.nan_fraction)}</Status>
                  )}
                </td>
                <td className="px-4 py-2">
                  {s.frames_local >= 3 ? (
                    <Status tone="good">{s.frames_local} present</Status>
                  ) : s.frames_local > 0 ? (
                    <Status tone="warn">{s.frames_local} present, too few for a triplet</Status>
                  ) : (
                    <Status tone="bad">None present</Status>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </TableScroll>
  );
}
