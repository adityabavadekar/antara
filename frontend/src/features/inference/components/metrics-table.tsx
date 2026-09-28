import { ArrowDown, ArrowUp, CircleCheck } from "lucide-react";

import { Unavailable } from "@/components/layout/panel";
import { Status } from "@/components/layout/status";
import type { MetricsV2 } from "@/lib/api-workspace";
import { fmtNum } from "@/lib/format";
import { cn } from "@/lib/utils";

type Row = {
  label: string;
  unit: string;
  digits: number;
  higher: boolean;
  /** v2 metrics are absent on an older API; the row then says so instead of showing "-". */
  v2: boolean;
  get: (m: MetricsV2) => number | null | undefined;
};

const ROWS: Row[] = [
  { label: "SSIM", unit: "", digits: 3, higher: true, v2: false, get: (m) => m.ssim },
  { label: "PSNR", unit: "dB", digits: 2, higher: true, v2: false, get: (m) => m.psnr },
  { label: "MAE", unit: "K", digits: 2, higher: false, v2: false, get: (m) => m.mae_k ?? m.l1_k },
  { label: "MSE", unit: "K²", digits: 2, higher: false, v2: true, get: (m) => m.mse_k2 },
  { label: "RMSE", unit: "K", digits: 2, higher: false, v2: false, get: (m) => m.rmse_k },
  { label: "Dice at 240 K", unit: "", digits: 3, higher: true, v2: true, get: (m) => m.dice_240k },
  { label: "Centroid shift", unit: "px", digits: 1, higher: false, v2: true, get: (m) => m.centroid_shift_px },
  { label: "Max error", unit: "K", digits: 2, higher: false, v2: false, get: (m) => m.max_error_k },
];

const isV2 = (m: MetricsV2 | null) => m !== null && "mse_k2" in m;

/** Model against the linear blend on the same crop. The better value in each row carries an
 *  icon, the word "better" and weight as well as colour, so it reads without colour. */
export function MetricsTable({ model, blend }: { model: MetricsV2 | null; blend: MetricsV2 | null }) {
  if (!model && !blend) {
    return (
      <Unavailable>
        No metrics: there is no observed midpoint T1 to score against. Pick a corpus pair marked
        &ldquo;truth&rdquo;, or add T1 to the upload.
      </Unavailable>
    );
  }
  const v2 = isV2(model) || isV2(blend);
  let modelWins = 0;
  let compared = 0;

  const rows = ROWS.map((r) => {
    const m = model ? (r.get(model) ?? null) : null;
    const b = blend ? (r.get(blend) ?? null) : null;
    const winner = m === null || b === null || m === b ? null : (r.higher ? m > b : m < b) ? "model" : "blend";
    if (winner) {
      compared++;
      if (winner === "model") modelWins++;
    }
    const missing = r.v2 && !v2;
    return { r, m, b, winner, missing };
  });

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 border-b border-rule px-3 py-2 text-xs">
        {compared ? (
          <Status tone={modelWins * 2 > compared ? "good" : modelWins * 2 === compared ? "neutral" : "bad"}>
            Model better on {modelWins} of {compared}
          </Status>
        ) : (
          <Status tone="neutral">No comparable metrics</Status>
        )}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">Model and linear blend scores against the observed midpoint</caption>
          <thead>
            <tr className="border-b border-rule text-left text-xs text-ink-muted">
              <th scope="col" className="px-3 py-2 font-medium">Metric</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">Model</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">Blend</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-rule">
            {rows.map(({ r, m, b, winner, missing }) => {
              const Dir = r.higher ? ArrowUp : ArrowDown;
              return (
                <tr key={r.label}>
                  <th scope="row" className="px-3 py-1.5 text-left font-normal text-ink">
                    <span className="whitespace-nowrap">
                      {r.label}
                      {r.unit ? <span className="text-ink-muted"> ({r.unit})</span> : null}
                    </span>
                    <span
                      className="ml-1 inline-flex items-center text-ink-muted"
                      title={r.higher ? "Higher is better" : "Lower is better"}
                    >
                      <Dir aria-hidden className="size-3" />
                      <span className="sr-only">{r.higher ? ", higher is better" : ", lower is better"}</span>
                    </span>
                  </th>
                  {missing ? (
                    <td colSpan={2} className="px-3 py-1.5 text-right text-xs text-ink-muted">
                      Needs API update
                    </td>
                  ) : (
                    <>
                      <Cell value={m} digits={r.digits} best={winner === "model"} />
                      <Cell value={b} digits={r.digits} best={winner === "blend"} />
                    </>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="border-t border-rule px-3 py-2 text-xs text-ink-muted">
        Arrows give the better direction. The better value per row is bold with a check and the
        word &ldquo;better&rdquo;. A dash is a value the API could not compute (for centroid shift:
        no pixels colder than 240 K).
        {!v2 ? " MSE, Dice and centroid shift arrive with the v2 API." : ""}
      </p>
    </div>
  );
}

function Cell({ value, digits, best }: { value: number | null; digits: number; best: boolean }) {
  return (
    <td className={cn("px-3 py-1.5 text-right whitespace-nowrap tabular", best ? "font-semibold text-success" : "text-ink")}>
      {best ? <CircleCheck aria-hidden className="mr-1 inline size-3.5 align-[-2px]" /> : null}
      {fmtNum(value, digits)}
      {best ? <span className="block text-xs font-normal">better</span> : null}
    </td>
  );
}
