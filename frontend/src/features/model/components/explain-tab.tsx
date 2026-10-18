import { ArrowDown, ArrowUp } from "lucide-react";

import { ExternalLink } from "@/components/layout/external-link";
import { EmptyState, Panel, ProbeNotice, Row, Rows, TableScroll } from "@/components/layout/panel";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Attribution, Probe } from "@/lib/api";
import { getSensorLabel } from "@/lib/config";
import { fmtNum } from "@/lib/format";

export async function ExplainTab({ result }: { result: Probe<Attribution> }) {
  if (result.state !== "ok") {
    return (
      <Panel title="Explainability" id="xai-none">
        <ProbeNotice result={result} endpoint="GET /v1/explain/attribution" label="Attribution" />
      </Panel>
    );
  }
  const a = result.data;
  if (!a.available || !a.importance?.length) {
    return (
      <Panel title="Explainability" id="xai-none">
        <EmptyState>{a.reason ?? "No explainability run yet."}</EmptyState>
      </Panel>
    );
  }
  const sensorLabel = await getSensorLabel();
  const max = Math.max(...a.importance.map((r) => r.mean_abs_shap)) || 1;
  const labels = a.importance.map((r) => [r.feature, r.label] as const).sort((x, y) => y[0].length - x[0].length);
  const readable = (rule: string) => labels.reduce((t, [f, l]) => t.replaceAll(f, l), rule);
  return (
    <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
      <Panel
        title="What lowers SSIM"
        id="xai-shap"
        description="Mean |SHAP| of each scene statistic on a surrogate of per-crop SSIM."
      >
        <ul className="space-y-2 px-4 pb-4">
          {a.importance.map((r) => (
            <li key={r.feature} className="grid grid-cols-[minmax(9rem,14rem)_1fr_4.5rem] items-center gap-3 text-sm">
              <span className="truncate">{r.label}</span>
              <span className="h-2 rounded-full bg-muted">
                <span className="block h-2 rounded-full bg-primary" style={{ width: `${(100 * r.mean_abs_shap) / max}%` }} />
              </span>
              <span className="flex items-center justify-end gap-1 tabular text-muted-foreground">
                {r.direction < 0 ? (
                  <ArrowDown aria-label="more lowers SSIM" className="size-3.5 text-error" />
                ) : r.direction > 0 ? (
                  <ArrowUp aria-label="more raises SSIM" className="size-3.5 text-success" />
                ) : null}
                {fmtNum(r.mean_abs_shap, 4)}
              </span>
            </li>
          ))}
        </ul>
      </Panel>
      <Panel title="Surrogate" id="xai-surrogate">
        <Rows>
          <Row label="Model">{a.surrogate}</Row>
          <Row label="Crops">
            <span className="tabular">{a.crops}</span>
          </Row>
          <Row label="CV R²">
            <span className="tabular">{fmtNum(a.surrogate_r2_cv, 3)}</span>
          </Row>
          <Row label="Explains">
            <span className="font-mono text-xs break-all">{a.model_version ?? "-"}</span>
          </Row>
          <Row label="Run">
            <ExternalLink href={a.mlflow_run_url ?? null} className="font-mono text-xs">
              {a.run_name ?? "-"}
            </ExternalLink>
          </Row>
        </Rows>
        <p className="px-4 py-3 text-xs text-muted-foreground">Explains the surrogate, not the network.</p>
      </Panel>
      {a.worst_cases?.length ? (
        <Panel title="Worst crops (LIME)" id="xai-lime" className="lg:col-span-2">
          <TableScroll label="Worst crops">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Sensor</TableHead>
                  <TableHead className="text-right">Gap</TableHead>
                  <TableHead className="text-right">SSIM</TableHead>
                  <TableHead>Main reasons</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {a.worst_cases.map((c, i) => (
                  <TableRow key={i}>
                    <TableCell>{sensorLabel(c.sensor)}</TableCell>
                    <TableCell className="text-right tabular">{c.gap_min} min</TableCell>
                    <TableCell className="text-right tabular">{fmtNum(c.ssim, 3)}</TableCell>
                    <TableCell className="text-xs">
                      {c.reasons
                        .filter((r) => r.weight < 0)
                        .slice(0, 2)
                        .map((r) => readable(r.rule))
                        .join("; ") || "-"}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableScroll>
        </Panel>
      ) : null}
    </div>
  );
}
