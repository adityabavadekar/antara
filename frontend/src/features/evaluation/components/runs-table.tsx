import { ExternalLink } from "@/components/layout/external-link";
import { Status } from "@/components/layout/status";
import { TableScroll } from "@/components/layout/panel";
import { mlflowRunLink, type EvalRun } from "@/lib/api";
import { fmtNum, fmtTime } from "@/lib/format";
import { cn } from "@/lib/utils";

const th = "px-3 py-2 font-medium whitespace-nowrap";
const td = "px-3 py-2 whitespace-nowrap";

/** Every finished run on the test split, best SSIM first, with the linear-blend baseline
 *  kept in the ranking as the reference a model has to beat. */
export function RunsTable({
  runs,
  baselineId,
  servedRunId = null,
  mlflow = null,
}: {
  runs: EvalRun[];
  baselineId: string | null;
  servedRunId?: string | null;
  mlflow?: string | null;
}) {
  const best = runs.find((r) => r.run_id !== baselineId && r.test.ssim_mean != null)?.run_id ?? null;
  return (
    <TableScroll label="Run comparison">
      <table className="w-full text-sm">
        <caption className="sr-only">Test-split metrics per run, sorted by mean SSIM</caption>
        <thead>
          <tr className="border-b border-rule text-left text-xs text-ink-muted">
            <th scope="col" className={th}>Run</th>
            <th scope="col" className={th}>Group</th>
            <th scope="col" className={th}>Train sensors</th>
            <th scope="col" className={`${th} text-right`}>SSIM ↑</th>
            <th scope="col" className={`${th} text-right`}>L1 K ↓</th>
            <th scope="col" className={`${th} text-right`}>PSNR ↑</th>
            <th scope="col" className={`${th} text-right`}>Dice 240 K ↑</th>
            <th scope="col" className={`${th} text-right`}>Best epoch</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-rule">
          {runs.map((r) => {
            const isBase = r.run_id === baselineId;
            return (
              <tr key={r.run_id} className={cn(isBase && "bg-page")}>
                <th scope="row" className={`${td} text-left align-top font-normal`}>
                  <div className="w-64 whitespace-normal sm:w-80">
                    <span className="flex flex-wrap items-center gap-2">
                      {mlflow ? (
                        <ExternalLink href={mlflowRunLink(mlflow, r.run_id)} className="font-mono text-xs break-all">
                          {r.name}
                        </ExternalLink>
                      ) : (
                        <span className="font-mono text-xs break-all text-ink">{r.name}</span>
                      )}
                      {r.run_id === servedRunId ? <Status tone="good">Serving</Status> : null}
                      {isBase ? <Status tone="neutral">Reference baseline</Status> : null}
                      {r.run_id === best ? <Status tone="good">Best SSIM</Status> : null}
                    </span>
                    {r.note ? <span className="mt-0.5 block text-xs text-ink-muted">{r.note}</span> : null}
                    <span className="mt-0.5 block font-mono text-xs text-ink-muted">
                      {r.model ?? "-"} · {fmtTime(r.start_time)}
                    </span>
                  </div>
                </th>
                <td className={td}>{r.group ?? "-"}</td>
                <td className={`${td} text-xs`}>{r.train_sensors?.split(",").join(", ") ?? "-"}</td>
                <td className={`${td} text-right tabular`}>{fmtNum(r.test.ssim_mean, 3)}</td>
                <td className={`${td} text-right tabular`}>{fmtNum(r.test.l1_k_mean, 2)}</td>
                <td className={`${td} text-right tabular`}>{fmtNum(r.test.psnr_mean, 2)}</td>
                <td className={`${td} text-right tabular`}>{fmtNum(r.test.dice_240k_mean, 3)}</td>
                <td className={`${td} text-right tabular`}>{r.best_epoch ?? "-"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </TableScroll>
  );
}
