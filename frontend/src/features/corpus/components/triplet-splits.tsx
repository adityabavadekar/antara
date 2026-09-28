import { TableScroll } from "@/components/layout/panel";
import type { SensorCoverage } from "@/lib/api";
import { getSensorLabel } from "@/lib/config";
import { fmtInt, fmtPct } from "@/lib/format";

type SplitCount = { split: string; sensor: string; gap_min: number; n: number };

/** The per-gap train-to-test ratio underpins the domain-shift analysis (10-min sensors to INSAT). */
export async function TripletSplits({
  sensors,
  splits,
}: {
  sensors: SensorCoverage[];
  splits: SplitCount[];
}) {
  const sensorLabel = await getSensorLabel();
  const key = (s: string, g: number) => `${s}|${g}`;
  const bySplit = new Map<string, Record<string, number>>();
  for (const c of splits) {
    const k = key(c.sensor, c.gap_min);
    bySplit.set(k, { ...(bySplit.get(k) ?? {}), [c.split]: c.n });
  }
  const rows: { sensor: string; gap: number; corpus: number | null }[] = [];
  const seen = new Set<string>();
  for (const s of sensors) {
    for (const [g, n] of Object.entries(s.triplets_by_gap ?? {})) {
      rows.push({ sensor: s.sensor, gap: Number(g), corpus: n });
      seen.add(key(s.sensor, Number(g)));
    }
  }
  for (const c of splits) {
    if (!seen.has(key(c.sensor, c.gap_min))) {
      rows.push({ sensor: c.sensor, gap: c.gap_min, corpus: null });
      seen.add(key(c.sensor, c.gap_min));
    }
  }
  rows.sort((a, b) => a.sensor.localeCompare(b.sensor) || a.gap - b.gap);
  const has = splits.length > 0;

  return (
    <>
      <TableScroll label="Triplets per gap and split">
        <table className="w-full text-sm">
          <caption className="sr-only">Triplet counts per sensor, gap duration and split</caption>
          <thead>
            <tr className="border-b border-rule text-left text-xs text-ink-muted">
              <th scope="col" className="px-4 py-2 font-medium">Sensor</th>
              <th scope="col" className="px-4 py-2 text-right font-medium">Gap</th>
              <th scope="col" className="px-4 py-2 text-right font-medium">Corpus</th>
              <th scope="col" className="px-4 py-2 text-right font-medium">Train</th>
              <th scope="col" className="px-4 py-2 text-right font-medium">Val</th>
              <th scope="col" className="px-4 py-2 text-right font-medium">Test</th>
              <th scope="col" className="px-4 py-2 text-right font-medium">Test share</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-rule">
            {rows.map((r) => {
              const sp = bySplit.get(key(r.sensor, r.gap));
              const total = sp ? (sp.train ?? 0) + (sp.val ?? 0) + (sp.test ?? 0) : 0;
              const cell = (v: number | undefined) =>
                sp && v != null ? fmtInt(v) : <span className="text-ink-muted">{has ? "0" : "not logged"}</span>;
              return (
                <tr key={key(r.sensor, r.gap)}>
                  <th scope="row" className="px-4 py-2 text-left font-normal whitespace-nowrap">
                    {sensorLabel(r.sensor)}
                  </th>
                  <td className="px-4 py-2 text-right tabular">{r.gap} min</td>
                  <td className="px-4 py-2 text-right tabular">{r.corpus != null ? fmtInt(r.corpus) : <span className="text-ink-muted">-</span>}</td>
                  <td className="px-4 py-2 text-right tabular">{cell(sp?.train)}</td>
                  <td className="px-4 py-2 text-right tabular">{cell(sp?.val)}</td>
                  <td className="px-4 py-2 text-right tabular">{cell(sp?.test)}</td>
                  <td className="px-4 py-2 text-right tabular">{total ? fmtPct((sp?.test ?? 0) / total) : "-"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </TableScroll>
    </>
  );
}
