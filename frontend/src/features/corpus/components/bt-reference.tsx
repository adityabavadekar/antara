import { TableScroll } from "@/components/layout/panel";
import { Status } from "@/components/layout/status";
import type { SensorMonitoring } from "@/lib/api";
import { fmtNum, fmtPct, sensorLabel } from "@/lib/format";

type Ref = NonNullable<SensorMonitoring["reference"]>;

const W = 520;
const ROW = 34;
const M = { left: 92, right: 16, top: 22, bottom: 26 };

/** Brightness temperature per sensor against the reference the drift test uses. The wide
 *  band is the reference frame's pixel spread (mean +/- std); the narrow band is where a
 *  served frame's mean may fall before the z-test calls drift (mean +/- z x frame-to-frame
 *  spread); the diamond is the live mean over recent served predictions. */
export function BtReference({ sensors }: { sensors: SensorMonitoring[] }) {
  const rows = sensors.filter((s) => s.reference?.bt_mean_k != null);
  if (!rows.length) return null;

  const zOf = (s: SensorMonitoring) => s.tests?.find((t) => t.name.includes("bt_mean"))?.threshold ?? 3;
  const vals = rows.flatMap((s) => {
    const r = s.reference as Ref;
    return [r.bt_mean_k - r.bt_std_k, r.bt_mean_k + r.bt_std_k, s.live?.bt_mean_k ?? r.bt_mean_k];
  });
  const lo = Math.floor((Math.min(...vals) - 5) / 10) * 10;
  const hi = Math.ceil((Math.max(...vals) + 5) / 10) * 10;
  const x = (k: number) => M.left + ((k - lo) / (hi - lo || 1)) * (W - M.left - M.right);
  const H = M.top + rows.length * ROW + M.bottom;
  const ticks: number[] = [];
  for (let t = lo; t <= hi; t += (hi - lo) / 10 >= 10 ? 20 : 10) ticks.push(t);

  const summary = rows
    .map((s) => {
      const r = s.reference as Ref;
      return `${sensorLabel(s.sensor)}: reference ${fmtNum(r.bt_mean_k, 1)} K, pixel std ${fmtNum(r.bt_std_k, 1)} K${
        s.live ? `, live ${fmtNum(s.live.bt_mean_k, 1)} K` : ", no live traffic"
      }`;
    })
    .join("; ");

  return (
    <div>
      <figure className="p-4">
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Brightness temperature against the drift reference. ${summary}`} className="h-auto w-full">
          {ticks.map((t) => (
            <g key={t}>
              <line x1={x(t)} x2={x(t)} y1={M.top - 6} y2={H - M.bottom} className="stroke-rule" strokeWidth={1} />
              <text x={x(t)} y={H - M.bottom + 14} textAnchor="middle" className="fill-ink-muted text-[12px] tabular">
                {t}
              </text>
            </g>
          ))}
          <text x={W - M.right} y={H - 2} textAnchor="end" className="fill-ink-muted text-[12px]">
            brightness temperature, K
          </text>
          {rows.map((s, i) => {
            const r = s.reference as Ref;
            const cy = M.top + i * ROW + ROW / 2;
            const z = zOf(s);
            const spread = r.bt_mean_spread_k ?? null;
            return (
              <g key={s.sensor}>
                <text x={M.left - 8} y={cy} dy="0.32em" textAnchor="end" className="fill-ink text-[12px]">
                  {sensorLabel(s.sensor)}
                </text>
                <rect x={x(r.bt_mean_k - r.bt_std_k)} y={cy - 8} width={x(r.bt_mean_k + r.bt_std_k) - x(r.bt_mean_k - r.bt_std_k)} height={16} className="fill-chart-4" fillOpacity={0.18} />
                {spread != null ? (
                  <rect x={x(r.bt_mean_k - z * spread)} y={cy - 4} width={Math.max(1, x(r.bt_mean_k + z * spread) - x(r.bt_mean_k - z * spread))} height={8} className="fill-chart-1" fillOpacity={0.35} />
                ) : null}
                <line x1={x(r.bt_mean_k)} x2={x(r.bt_mean_k)} y1={cy - 10} y2={cy + 10} className="stroke-chart-1" strokeWidth={2} />
                {s.live ? (
                  <path
                    d={`M${x(s.live.bt_mean_k)},${cy - 7}l7,7l-7,7l-7,-7z`}
                    className={s.drifted ? "fill-error stroke-surface" : "fill-ink stroke-surface"}
                    strokeWidth={1.5}
                  />
                ) : null}
              </g>
            );
          })}
        </svg>
        <figcaption className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-muted">
          <span className="flex items-center gap-1.5">
            <span aria-hidden className="inline-block h-3 w-5 bg-chart-4/20" /> Reference pixel spread (mean ± std)
          </span>
          <span className="flex items-center gap-1.5">
            <span aria-hidden className="inline-block h-2 w-5 bg-chart-1/35" /> Drift acceptance band (mean ± z × frame spread)
          </span>
          <span className="flex items-center gap-1.5">
            <span aria-hidden className="inline-block h-3 w-0.5 bg-chart-1" /> Reference mean
          </span>
          <span className="flex items-center gap-1.5">
            <span aria-hidden className="inline-block size-2.5 rotate-45 bg-ink" /> Live mean of served predictions
          </span>
        </figcaption>
      </figure>
      <TableScroll label="Reference statistics">
        <table className="w-full border-t border-rule text-sm">
          <caption className="sr-only">Drift reference statistics per sensor</caption>
          <thead>
            <tr className="border-b border-rule text-left text-xs text-ink-muted">
              <th scope="col" className="px-4 py-2 font-medium">Sensor</th>
              <th scope="col" className="px-4 py-2 text-right font-medium">Reference frames</th>
              <th scope="col" className="px-4 py-2 text-right font-medium">Mean BT</th>
              <th scope="col" className="px-4 py-2 text-right font-medium">Pixel std</th>
              <th scope="col" className="px-4 py-2 text-right font-medium">Frame spread</th>
              <th scope="col" className="px-4 py-2 text-right font-medium">Cloud &lt;240 K</th>
              <th scope="col" className="px-4 py-2 text-right font-medium">Live mean</th>
              <th scope="col" className="px-4 py-2 font-medium">Drift</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-rule">
            {rows.map((s) => {
              const r = s.reference as Ref;
              return (
                <tr key={s.sensor}>
                  <th scope="row" className="px-4 py-2 text-left font-normal whitespace-nowrap">
                    {sensorLabel(s.sensor)}
                    {r.space_masked ? <span className="block text-xs text-ink-muted">off-disk space masked</span> : null}
                  </th>
                  <td className="px-4 py-2 text-right tabular">{r.frames}</td>
                  <td className="px-4 py-2 text-right tabular">{fmtNum(r.bt_mean_k, 1)} K</td>
                  <td className="px-4 py-2 text-right tabular">{fmtNum(r.bt_std_k, 1)} K</td>
                  <td className="px-4 py-2 text-right tabular">{r.bt_mean_spread_k != null ? `${fmtNum(r.bt_mean_spread_k, 2)} K` : "-"}</td>
                  <td className="px-4 py-2 text-right tabular">{fmtPct(r.cloud_fraction_240k)}</td>
                  <td className="px-4 py-2 text-right tabular">{s.live ? `${fmtNum(s.live.bt_mean_k, 1)} K` : "no traffic"}</td>
                  <td className="px-4 py-2">
                    {s.drifted ? <Status tone="bad">Drifted</Status> : s.live ? <Status tone="good">Within reference</Status> : <Status tone="neutral">Not tested</Status>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </TableScroll>
    </div>
  );
}
