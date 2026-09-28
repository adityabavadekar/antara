import { TableScroll } from "@/components/layout/panel";
import type { EvalRun, MetricSpec } from "@/lib/api";
import { metricHeading } from "@/lib/config";
import { fmtNum } from "@/lib/format";
import { isBaseline } from "@/features/evaluation/analysis";

const th = "px-4 py-2 font-medium whitespace-nowrap";
const td = "px-4 py-2 whitespace-nowrap";

/** The selected run against the baseline run the API returns (the linear blend), test split. */
export function BaselineTable({
  run,
  baseline,
  metrics,
}: {
  run: EvalRun;
  baseline: EvalRun | null;
  metrics: MetricSpec[];
}) {
  const b = isBaseline(run, baseline) ? null : baseline;
  const d = (m: number | null | undefined, x: number | null | undefined, digits: number) =>
    m != null && x != null ? `${m - x > 0 ? "+" : ""}${(m - x).toFixed(digits)}` : "-";
  const rows = [run, ...(b ? [b] : [])];

  return (
    <TableScroll label="Run against baseline">
      <table className="w-full text-sm">
        <caption className="sr-only">Test-split metrics of {run.name} against the baseline</caption>
        <thead>
          <tr className="border-b text-left text-xs text-muted-foreground">
            <th scope="col" className={th}>Run</th>
            {metrics.map((m) => (
              <th key={m.key} scope="col" className={`${th} text-right`}>
                {metricHeading(m)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y">
          {rows.map((r) => (
            <tr key={r.run_id}>
              <th scope="row" className={`${td} text-left font-normal`}>
                <span className="font-mono text-xs">{r.name}</span>
                {r === b ? <span className="ml-2 text-xs text-muted-foreground">baseline</span> : null}
              </th>
              {metrics.map((m) => (
                <td key={m.key} className={`${td} text-right tabular`}>
                  {fmtNum(r.test?.[`${m.key}_mean`], m.digits)}
                </td>
              ))}
            </tr>
          ))}
          {b ? (
            <tr className="bg-muted/40 text-xs">
              <th scope="row" className={`${td} text-left font-medium`}>Difference</th>
              {metrics.map((m) => (
                <td key={m.key} className={`${td} text-right tabular`}>
                  {d(run.test?.[`${m.key}_mean`], b.test?.[`${m.key}_mean`], m.digits)}
                </td>
              ))}
            </tr>
          ) : null}
        </tbody>
      </table>
    </TableScroll>
  );
}
