import { TableScroll } from "@/components/layout/panel";
import { Status } from "@/components/layout/status";
import type { EvalRun } from "@/lib/api";
import { fmtNum } from "@/lib/format";
import { BASELINES, isBaseline } from "@/features/evaluation/analysis";

const th = "px-3 py-2 font-medium whitespace-nowrap";
const td = "px-3 py-2 whitespace-nowrap";

/** Our model against every baseline the spec names, as one table on the test split. Only the
 *  linear blend has a run; the rest are listed as not measured rather than left out. */
export function BaselineTable({ run, baseline }: { run: EvalRun; baseline: EvalRun | null }) {
  const self = isBaseline(run, baseline);
  const b = self ? null : baseline;
  const d = (m: number | null | undefined, x: number | null | undefined, digits: number) =>
    m != null && x != null ? `${m - x > 0 ? "+" : ""}${(m - x).toFixed(digits)}` : "-";

  return (
    <TableScroll label="Model against baselines">
      <table className="w-full text-sm">
        <caption className="sr-only">Test-split metrics of {run.name} against each baseline</caption>
        <thead>
          <tr className="border-b border-rule text-left text-xs text-ink-muted">
            <th scope="col" className={th}>Method</th>
            <th scope="col" className={th}>Status</th>
            <th scope="col" className={`${th} text-right`}>SSIM ↑</th>
            <th scope="col" className={`${th} text-right`}>L1 K ↓</th>
            <th scope="col" className={`${th} text-right`}>PSNR dB ↑</th>
            <th scope="col" className={`${th} text-right`}>Dice 240 K ↑</th>
            <th scope="col" className={`${th} text-right`}>Model SSIM gain</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-rule">
          <tr className="bg-page">
            <th scope="row" className={`${td} text-left font-normal`}>
              <span className="font-semibold text-ink">{self ? "Linear blend (selected run)" : "Antara model"}</span>
              <span className="block font-mono text-xs text-ink-muted">{run.name}</span>
            </th>
            <td className={td}>
              <Status tone="good">Measured</Status>
            </td>
            <td className={`${td} text-right tabular`}>{fmtNum(run.test?.ssim_mean, 3)}</td>
            <td className={`${td} text-right tabular`}>{fmtNum(run.test?.l1_k_mean, 2)}</td>
            <td className={`${td} text-right tabular`}>{fmtNum(run.test?.psnr_mean, 2)}</td>
            <td className={`${td} text-right tabular`}>{fmtNum(run.test?.dice_240k_mean, 3)}</td>
            <td className={`${td} text-right text-ink-muted`}>reference row</td>
          </tr>
          {BASELINES.filter((x) => !(self && x.id === "blend")).map((x) => {
            const measured = x.id === "blend" && b;
            return (
              <tr key={x.id}>
                <th scope="row" className={`${td} text-left font-normal`}>
                  <span className="text-ink">{x.name}</span>
                  <span className="block text-xs text-ink-muted">{measured ? <span className="font-mono">{b.name}</span> : x.note}</span>
                </th>
                <td className={td}>
                  {measured ? (
                    <Status tone="good">Measured</Status>
                  ) : x.id === "blend" ? (
                    <Status tone="warn">No baseline run</Status>
                  ) : (
                    <Status tone="neutral">Not yet measured</Status>
                  )}
                </td>
                {measured ? (
                  <>
                    <td className={`${td} text-right tabular`}>{fmtNum(b.test?.ssim_mean, 3)}</td>
                    <td className={`${td} text-right tabular`}>{fmtNum(b.test?.l1_k_mean, 2)}</td>
                    <td className={`${td} text-right tabular`}>{fmtNum(b.test?.psnr_mean, 2)}</td>
                    <td className={`${td} text-right tabular`}>{fmtNum(b.test?.dice_240k_mean, 3)}</td>
                    <td className={`${td} text-right tabular`}>{d(run.test?.ssim_mean, b.test?.ssim_mean, 3)}</td>
                  </>
                ) : (
                  <td colSpan={5} className={`${td} text-center text-xs text-ink-muted`}>
                    missing: no run has scored this method on the test split
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </TableScroll>
  );
}
