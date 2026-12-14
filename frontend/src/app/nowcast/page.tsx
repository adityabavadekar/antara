import snapshot from "@/recorded/snapshot.json";
import { fmtTime } from "@/lib/format";
export default function Page() {
  const data = snapshot["/v1/nowcast/insat3ds/regions"];
  return (
    <div className="space-y-5 p-5">
      <h2 className="text-xl font-semibold">INSAT-3DS · Historical storm watch</h2>
      <p>
        Last observation {fmtTime(data.latest)} · {data.totals.warning} warnings and {data.totals.watch} watches across the
        recorded window.
      </p>
      <div className="grid gap-4 xl:grid-cols-2">
        {data.regions.map((r) => (
          <section id={r.id} key={r.id} className="scroll-mt-20 rounded-xl border bg-card p-4 target:border-primary">
            <h3 className="font-semibold">{r.label}</h3>
            <p className="mb-4 text-sm text-muted-foreground">
              {r.counts.warning} warnings · {r.counts.watch} watches
            </p>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm tabular-nums">
                <thead>
                  <tr>
                    <th>Time (UTC)</th>
                    <th>Level</th>
                    <th>Area</th>
                    <th>Cloud top</th>
                  </tr>
                </thead>
                <tbody>
                  {r.top.map((c, i) => (
                    <tr key={i} className="border-t">
                      <td className="py-2">{c.time.slice(11, 16)}</td>
                      <td className={c.severity === "warning" ? "text-destructive" : ""}>{c.severity}</td>
                      <td>{c.area_km2} km²</td>
                      <td>{(c.min_bt_k - 273.15).toFixed(1)} °C</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}
