import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";

import { TableScroll } from "@/components/layout/panel";
import { Status } from "@/components/layout/status";
import { getSensorLabel } from "@/lib/config";
import { fmtNum } from "@/lib/format";
import type { ScoreRow } from "@/lib/model";
import { cn } from "@/lib/utils";

export async function Scorecard({ rows, caption }: { rows: ScoreRow[]; caption: string }) {
  const sensorLabel = await getSensorLabel();
  const sensors = [...new Set(rows.map((r) => r.sensor))].sort();
  const gaps = [...new Set(rows.map((r) => r.gap_min))].sort((a, b) => a - b);
  const cell = new Map(rows.map((r) => [`${r.sensor}|${r.gap_min}`, r]));

  return (
    <TableScroll label="Per-sensor scorecard">
      <table className="w-full text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="border-b border-rule text-left text-xs text-ink-muted">
            <th scope="col" className="px-4 py-2 font-medium">Sensor</th>
            {gaps.map((g) => (
              <th key={g} scope="col" className="px-3 py-2 text-right font-medium whitespace-nowrap">
                {g} min
              </th>
            ))}
            <th scope="col" className="px-4 py-2 font-medium">vs blend</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-rule">
          {sensors.map((s) => {
            const mine = gaps.map((g) => cell.get(`${s}|${g}`)).filter((r): r is ScoreRow => Boolean(r));
            const compared = mine.filter((r) => r.ssim != null && r.blend_ssim != null);
            const wins = compared.filter((r) => r.ssim! > r.blend_ssim!).length;
            return (
              <tr key={s}>
                <th scope="row" className="px-4 py-2 text-left font-normal whitespace-nowrap text-ink">
                  {sensorLabel(s)}
                </th>
                {gaps.map((g) => {
                  const r = cell.get(`${s}|${g}`);
                  return (
                    <td key={g} className="px-3 py-2 text-right align-top whitespace-nowrap tabular">
                      {r ? <ScoreCell model={r.ssim} blend={r.blend_ssim} /> : <span className="text-ink-muted">-</span>}
                    </td>
                  );
                })}
                <td className="px-4 py-2 align-top">
                  {compared.length === 0 ? (
                    <Status tone="neutral">No blend</Status>
                  ) : wins === compared.length ? (
                    <Status tone="good">Better {wins}/{compared.length}</Status>
                  ) : wins === 0 ? (
                    <Status tone="bad">Better 0/{compared.length}</Status>
                  ) : (
                    <Status tone="warn">
                      Better {wins}/{compared.length}
                    </Status>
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

function ScoreCell({ model, blend }: { model: number | null; blend: number | null }) {
  const delta = model != null && blend != null ? model - blend : null;
  const Icon = delta == null || delta === 0 ? Minus : delta > 0 ? ArrowUpRight : ArrowDownRight;
  return (
    <span className="inline-flex flex-col items-end">
      <span className="text-ink">{fmtNum(model, 3)}</span>
      {delta != null ? (
        <span
          title={`Blend ${fmtNum(blend, 3)}`}
          className={cn(
            "inline-flex items-center gap-0.5 text-xs",
            delta > 0 ? "text-success" : delta < 0 ? "text-error" : "text-ink-muted",
          )}
        >
          <Icon aria-hidden className="size-3" />
          {delta > 0 ? "+" : ""}
          {delta.toFixed(3)}
          <span className="sr-only"> against blend {fmtNum(blend, 3)}</span>
        </span>
      ) : (
        <span className="text-xs text-ink-muted">-</span>
      )}
    </span>
  );
}
