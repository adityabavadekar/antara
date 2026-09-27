import { ArrowDown, ArrowUp } from "lucide-react";

import { Unavailable } from "@/components/layout/panel";
import type { FrameMetrics } from "@/lib/api";
import { fmtNum } from "@/lib/format";
import { cn } from "@/lib/utils";

const ROWS: { key: keyof FrameMetrics; label: string; digits: number; higher: boolean }[] = [
  { key: "l1_k", label: "L1 (K)", digits: 2, higher: false },
  { key: "rmse_k", label: "RMSE (K)", digits: 2, higher: false },
  { key: "psnr", label: "PSNR (dB)", digits: 2, higher: true },
  { key: "ssim", label: "SSIM", digits: 3, higher: true },
];

/** Model against the linear blend on the same crop. The better value of each row is
 *  marked by weight, colour and a text label, so it does not rely on colour. */
export function MetricsTable({ model, blend }: { model: FrameMetrics | null; blend: FrameMetrics | null }) {
  if (!model && !blend) {
    return (
      <Unavailable>
        No metrics: the observed midpoint T1 is not on disk for this pair. Pick a pair marked
        &ldquo;truth&rdquo;.
      </Unavailable>
    );
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <caption className="sr-only">Model and linear blend scores against the observed midpoint</caption>
        <thead>
          <tr className="border-b border-rule text-left text-xs text-ink-muted">
            <th scope="col" className="px-4 py-2 font-medium">Metric</th>
            <th scope="col" className="px-4 py-2 text-right font-medium">Model</th>
            <th scope="col" className="px-4 py-2 text-right font-medium">Linear blend</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-rule">
          {ROWS.map(({ key, label, digits, higher }) => {
            const m = model?.[key] ?? null;
            const b = blend?.[key] ?? null;
            const winner =
              m === null || b === null || m === b ? null : (higher ? m > b : m < b) ? "model" : "blend";
            const Dir = higher ? ArrowUp : ArrowDown;
            return (
              <tr key={key}>
                <th scope="row" className="px-4 py-2 text-left font-normal whitespace-nowrap text-ink">
                  {label}
                  <span className="ml-1.5 inline-flex items-center text-xs text-ink-muted">
                    <Dir aria-hidden className="size-3" />
                    <span className="sr-only">{higher ? "higher is better" : "lower is better"}</span>
                  </span>
                </th>
                <Cell value={m} digits={digits} best={winner === "model"} />
                <Cell value={b} digits={digits} best={winner === "blend"} />
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="border-t border-rule px-4 py-2 text-xs text-ink-muted">
        Arrows show the better direction. The better value per row is bold and marked &ldquo;better&rdquo;.
      </p>
    </div>
  );
}

function Cell({ value, digits, best }: { value: number | null; digits: number; best: boolean }) {
  return (
    <td className={cn("px-4 py-2 text-right whitespace-nowrap tabular", best ? "font-semibold text-success" : "text-ink")}>
      {fmtNum(value, digits)}
      {best ? <span className="ml-1.5 text-xs font-normal">better</span> : null}
    </td>
  );
}
