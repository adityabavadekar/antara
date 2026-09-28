import { ArrowDown, ArrowUp, CircleCheck } from "lucide-react";

import { Unavailable } from "@/components/layout/panel";
import { Status } from "@/components/layout/status";
import { useConfig } from "@/components/config-provider";
import type { MetricsV2 } from "@/lib/api-workspace";
import { fmtNum } from "@/lib/format";
import { cn } from "@/lib/utils";

// Scores from an API without the v2 keys lack these; their rows then say so instead of "-".
const isV2 = (m: MetricsV2 | null) => m !== null && "mse_k2" in m;

function valueOf(m: MetricsV2, key: string): number | null {
  const v = (m as Record<string, unknown>)[key];
  return typeof v === "number" ? v : null;
}

/** The better value carries an icon and the word "better", not only colour. */
export function MetricsTable({ model, blend }: { model: MetricsV2 | null; blend: MetricsV2 | null }) {
  const { metrics } = useConfig();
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

  const rows = metrics.map((r) => {
    const m = model ? valueOf(model, r.key) : null;
    const b = blend ? valueOf(blend, r.key) : null;
    const higher = r.higher_is_better;
    const winner = m === null || b === null || m === b ? null : (higher ? m > b : m < b) ? "model" : "blend";
    if (winner) {
      compared++;
      if (winner === "model") modelWins++;
    }
    const present = [model, blend].some((x) => x !== null && r.key in x);
    const missing = !present && !v2;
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
              const higher = r.higher_is_better;
              const Dir = higher ? ArrowUp : ArrowDown;
              return (
                <tr key={r.key}>
                  <th scope="row" className="px-3 py-1.5 text-left font-normal text-ink">
                    <span className="whitespace-nowrap">
                      {r.label}
                      {r.unit ? <span className="text-ink-muted"> ({r.unit})</span> : null}
                    </span>
                    <span
                      className="ml-1 inline-flex items-center text-ink-muted"
                      title={higher ? "Higher is better" : "Lower is better"}
                    >
                      <Dir aria-hidden className="size-3" />
                      <span className="sr-only">{higher ? ", higher is better" : ", lower is better"}</span>
                    </span>
                  </th>
                  {missing ? (
                    <td colSpan={2} className="px-3 py-1.5 text-right text-xs text-ink-muted">
                      Needs API v2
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
