import { ChevronRight, CircleCheck, CircleMinus } from "lucide-react";

import { ExternalLink } from "@/components/layout/external-link";
import { EmptyState, Panel, Row, Rows, TableScroll, Unavailable } from "@/components/layout/panel";
import { Badge } from "@/components/ui/badge";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { mlflowModelVersionLink, mlflowRunLink, type ModelCard, type ModelInfo, type RegistryEntry } from "@/lib/api";
import { getMetricSpecs, getSensorLabel, metricHeading } from "@/lib/config";
import { fmtNum, fmtTime } from "@/lib/format";
import type { ScoreRow } from "@/lib/model";
import { cn } from "@/lib/utils";

export function OverviewTab({ info, mlflow }: { info: ModelInfo; mlflow: string | null }) {
  const reg = info.registry;
  const s = info.serving;
  const status = (info.versions ?? []).find((v) => v.version === reg?.version)?.status;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title="Served version" id="model-served">
        {reg ? (
          <Rows>
            <Row label="Name">
              <span className="font-mono text-xs">{info.name}</span>
            </Row>
            <Row label="Alias">
              <Badge>{info.alias}</Badge>
            </Row>
            <Row label="Version">
              <ExternalLink href={info.mlflow_model_url ?? mlflowModelVersionLink(mlflow, info.name, reg.version)} className="tabular">
                v{reg.version}
              </ExternalLink>
            </Row>
            <Row label="Source run">
              <ExternalLink href={info.mlflow_run_url ?? mlflowRunLink(mlflow, reg.run_id)} className="font-mono text-xs">
                {reg.run_name ?? reg.run_id.slice(0, 12)}
              </ExternalLink>
            </Row>
            <Row label="Registered">
              <span className="font-mono text-xs">{fmtTime(reg.created)}</span>
            </Row>
            {status ? <Row label="Status">{status}</Row> : null}
          </Rows>
        ) : (
          <Unavailable>{info.registry_reason ?? "Not registered"}</Unavailable>
        )}
      </Panel>
      <Panel title="Serving" id="model-serving">
        {s ? (
          <Rows>
            <Row label="Backend">
              <span className="font-mono text-xs">{s.backend}</span>
            </Row>
            <Row label="Device">{s.device}</Row>
            <Row label="Baseline latency">
              <span className="tabular">{s.latency_baseline_ms != null ? `${fmtNum(s.latency_baseline_ms, 1)} ms` : "-"}</span>
            </Row>
            <Row label="Checkpoint">
              <span className="font-mono text-xs break-all">{s.checkpoint ?? "-"}</span>
            </Row>
          </Rows>
        ) : (
          <EmptyState>Not reported</EmptyState>
        )}
      </Panel>
    </div>
  );
}

/** The API's model card, verbatim: intended use, out of scope, failure modes, promotion rules. */
export function CardTab({ card }: { card: ModelCard | null | undefined }) {
  if (!card)
    return (
      <Panel title="Model card" id="model-card">
        <EmptyState>{card === undefined ? "Needs API v2" : "No model card"}</EmptyState>
      </Panel>
    );
  const floor = card.promotion_floor;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title="Intended use" id="card-use">
        <div className="px-4 pb-4 text-sm">{card.intended_use ?? <span className="text-muted-foreground">None</span>}</div>
      </Panel>
      <Panel title="Out of scope" id="card-oos">
        <Bullets items={card.out_of_scope} />
      </Panel>
      <Panel title="Known failure modes" id="card-fail">
        <Bullets items={card.known_failure_modes} />
      </Panel>
      <Panel title="Promotion rules" id="card-promo">
        {floor ? (
          <Rows>
            <Row label={`Minimum ${floor.metric.toUpperCase()}`}>
              <span className="tabular">{floor.min_value != null ? fmtNum(floor.min_value, 3) : "Not set"}</span>
            </Row>
            <Row label="No sensor regression">
              <Required on={floor.require_no_sensor_regression} />
            </Row>
            <Row label="Approval tag">
              <Required on={floor.require_approval_tag} />
            </Row>
          </Rows>
        ) : (
          <EmptyState>None</EmptyState>
        )}
      </Panel>
    </div>
  );
}

function Bullets({ items }: { items: string[] | null | undefined }) {
  if (!items?.length) return <EmptyState>None</EmptyState>;
  return (
    <ul className="list-disc space-y-1 px-4 pb-4 pl-8 text-sm marker:text-muted-foreground">
      {items.map((x) => (
        <li key={x}>{x}</li>
      ))}
    </ul>
  );
}

function Required({ on }: { on: boolean | undefined }) {
  const Icon = on ? CircleCheck : CircleMinus;
  return (
    <span className={cn("inline-flex items-center gap-1.5", on ? "text-success" : "text-muted-foreground")}>
      <Icon aria-hidden className="size-4" />
      {on ? "Required" : "Not required"}
    </span>
  );
}

/** Test scores per sensor and gap against the linear blend. */
export async function PerformanceTab({ scores }: { scores: { rows: ScoreRow[]; source: string } | null }) {
  const sensorLabel = await getSensorLabel();
  const [ssim, l1] = await getMetricSpecs("ssim", "l1_k");
  const u = (m: typeof l1) => (m.unit ? ` ${m.unit}` : "");
  const rows = [...(scores?.rows ?? [])].sort((a, b) => a.sensor.localeCompare(b.sensor) || a.gap_min - b.gap_min);
  return (
    <Panel title="Test split, per sensor and gap" description={scores ? `Source: ${scores.source}` : undefined} id="model-perf">
      {rows.length ? (
        <Table className="min-w-[40rem]">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead className="pl-4">Sensor</TableHead>
              <TableHead className="text-right">Gap</TableHead>
              <TableHead className="text-right">{metricHeading(ssim)}</TableHead>
              <TableHead className="text-right">Blend {ssim.label}{u(ssim)}</TableHead>
              <TableHead className="text-right">Δ {ssim.label}{u(ssim)}</TableHead>
              <TableHead className="text-right">{metricHeading(l1)}</TableHead>
              <TableHead className="text-right">Blend {l1.label}{u(l1)}</TableHead>
              <TableHead className="pr-4 text-right">Δ {l1.label}{u(l1)}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((r) => (
              <TableRow key={`${r.sensor}|${r.gap_min}`}>
                <TableCell className="pl-4">{sensorLabel(r.sensor)}</TableCell>
                <TableCell className="text-right tabular">{r.gap_min} min</TableCell>
                <TableCell className="text-right font-medium tabular">{fmtNum(r.ssim, ssim.digits)}</TableCell>
                <TableCell className="text-right text-muted-foreground tabular">{fmtNum(r.blend_ssim, ssim.digits)}</TableCell>
                <TableCell className="text-right tabular">
                  <Delta
                    v={r.ssim != null && r.blend_ssim != null ? r.ssim - r.blend_ssim : null}
                    digits={ssim.digits}
                    higher={ssim.higher_is_better}
                  />
                </TableCell>
                <TableCell className="text-right font-medium tabular">{fmtNum(r.l1_k, l1.digits)}</TableCell>
                <TableCell className="text-right text-muted-foreground tabular">{fmtNum(r.blend_l1_k, l1.digits)}</TableCell>
                <TableCell className="pr-4 text-right tabular">
                  <Delta
                    v={r.l1_k != null && r.blend_l1_k != null ? r.l1_k - r.blend_l1_k : null}
                    digits={l1.digits}
                    higher={l1.higher_is_better}
                  />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      ) : (
        <EmptyState>No per-sensor scores</EmptyState>
      )}
    </Panel>
  );
}

function Delta({ v, digits, higher }: { v: number | null; digits: number; higher: boolean }) {
  if (v == null) return <span className="text-muted-foreground">-</span>;
  const better = v === 0 ? null : higher ? v > 0 : v < 0;
  return (
    <span className={cn(better === true && "text-success", better === false && "text-error")}>
      {v > 0 ? "+" : ""}
      {v.toFixed(digits)}
      <span className="sr-only">{better === null ? " equal" : better ? " better" : " worse"}</span>
    </span>
  );
}

const day = (iso: string | undefined) => (iso ? iso.slice(0, 10) : null);

/** "a/b" ISO window as dates only. */
function windowDates(w: string | undefined): string {
  if (!w) return "-";
  const [a, b] = w.split("/");
  const da = day(a);
  const db = day(b);
  if (!da) return "-";
  return db && db !== da ? `${da} to ${db}` : da;
}

/** Code, sensors and the per-sensor split windows of the run behind the served version. */
export async function LineageTab({
  lineage,
  reason,
  repo,
  reg,
}: {
  lineage: Record<string, string> | null;
  reason: string | null;
  repo: string | null;
  reg: RegistryEntry | null;
}) {
  const sensorLabel = await getSensorLabel();
  const l = lineage ?? {};
  const sha = l.git_sha ?? null;
  const sensors = [
    ...new Set(
      Object.keys(l)
        .map((k) => /^(.+)\.(train|val|test)_window$/.exec(k)?.[1])
        .filter((s): s is string => Boolean(s)),
    ),
  ].sort();
  const trainSensors = (l.train_sensors ?? l.sensors ?? "").split(",").map((s) => s.trim()).filter(Boolean);

  return (
    <>
      {lineage && Object.keys(l).length ? (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
          <Panel title="Source" id="lineage-source">
            <Rows>
              <Row label="Code">
                {sha ? (
                  <ExternalLink href={repo && /^[0-9a-f]{7,40}$/i.test(sha) ? `${repo}/tree/${sha}` : null} className="font-mono text-xs">
                    {sha.slice(0, 12)}
                  </ExternalLink>
                ) : (
                  "-"
                )}
              </Row>
              <Row label="Train sensors">
                <span className="inline-flex flex-wrap justify-end gap-1">
                  {trainSensors.length
                    ? trainSensors.map((s) => (
                        <Badge key={s} variant="secondary">
                          {sensorLabel(s)}
                        </Badge>
                      ))
                    : "-"}
                </span>
              </Row>
              {l.gaps ? <Row label="Gaps">{l.gaps.split(",").map((g) => `${g.trim()} min`).join(", ")}</Row> : null}
              {l.split ? <Row label="Split">{l.split}</Row> : null}
            </Rows>
          </Panel>
          <Panel title="Split windows" id="lineage-windows">
            {sensors.length ? (
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead className="pl-4">Sensor</TableHead>
                    <TableHead>Train</TableHead>
                    <TableHead>Val</TableHead>
                    <TableHead className="pr-4">Test</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {sensors.map((s) => (
                    <TableRow key={s}>
                      <TableCell className="pl-4">{sensorLabel(s)}</TableCell>
                      <TableCell className="font-mono text-xs">{windowDates(l[`${s}.train_window`])}</TableCell>
                      <TableCell className="font-mono text-xs">{windowDates(l[`${s}.val_window`])}</TableCell>
                      <TableCell className="pr-4 font-mono text-xs">{windowDates(l[`${s}.test_window`])}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            ) : (
              <EmptyState>No windows recorded</EmptyState>
            )}
          </Panel>
        </div>
      ) : (
        <Panel title="Lineage" id="lineage-none">
          <Unavailable>{lineage ? "No lineage tags" : (reason ?? "No lineage")}</Unavailable>
        </Panel>
      )}
      <RawSection lineage={lineage} reg={reg} />
    </>
  );
}

function RawSection({ lineage, reg }: { lineage: Record<string, string> | null; reg: RegistryEntry | null }) {
  const groups: { title: string; entries: [string, string][] }[] = [
    { title: "Lineage tags", entries: Object.entries(lineage ?? {}) },
    { title: "Parameters", entries: Object.entries(reg?.params ?? {}) },
    { title: "Metrics", entries: Object.entries(reg?.metrics ?? {}).map(([k, v]) => [k, fmtNum(v, 4)] as [string, string]) },
    { title: "Tags", entries: Object.entries(reg?.tags ?? {}).filter(([k]) => !k.startsWith("mlflow.")) },
  ].map((g) => ({ ...g, entries: g.entries.sort(([a], [b]) => a.localeCompare(b)) }));
  if (!groups.some((g) => g.entries.length)) return null;
  return (
    <Collapsible className="group/raw rounded-xl border bg-card shadow-sm">
      <CollapsibleTrigger className="flex w-full items-center gap-2 rounded-xl px-4 py-3 text-left text-sm font-semibold hover:bg-muted/50 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none">
        <ChevronRight aria-hidden className="size-4 text-muted-foreground transition-transform group-data-[state=open]/raw:rotate-90" />
        Raw
        <span className="text-xs font-normal text-muted-foreground">registry entries</span>
      </CollapsibleTrigger>
      <CollapsibleContent>
        <div className="grid gap-4 border-t p-4 xl:grid-cols-2">
          {groups.map((g) => (
            <section key={g.title} aria-label={g.title} className="min-w-0 rounded-lg border">
              <h3 className="border-b px-3 py-2 text-xs font-medium text-muted-foreground">
                {g.title} <span className="tabular">({g.entries.length})</span>
              </h3>
              <div className="max-h-72 overflow-auto">
                <TableScroll>
                  <table className="w-full text-xs">
                    <tbody className="divide-y">
                      {g.entries.map(([k, v]) => (
                        <tr key={k}>
                          <th scope="row" className="w-1/2 px-3 py-1 text-left align-top font-mono font-normal break-all text-muted-foreground">
                            {k}
                          </th>
                          <td className="px-3 py-1 font-mono break-all">{v}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </TableScroll>
              </div>
            </section>
          ))}
        </div>
      </CollapsibleContent>
    </Collapsible>
  );
}

export async function HistoryTab({ info, mlflow }: { info: ModelInfo; mlflow: string | null }) {
  const [ssim, l1] = await getMetricSpecs("ssim", "l1_k");
  const versions = info.versions ?? [];
  const registry = mlflow ? `${mlflow.replace(/\/$/, "")}/#/models/${encodeURIComponent(info.name)}` : null;
  return (
    <Panel
      title="Registered versions"
      id="model-versions"
      actions={registry ? <ExternalLink href={registry} className="text-sm">Registry in MLflow</ExternalLink> : null}
    >
      {versions.length ? (
        <Table className="min-w-[44rem]">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead className="pl-4">Version</TableHead>
              <TableHead>Aliases</TableHead>
              <TableHead>Run</TableHead>
              <TableHead>Registered</TableHead>
              <TableHead>Status</TableHead>
              <TableHead className="text-right">{metricHeading(ssim)}</TableHead>
              <TableHead className="pr-4 text-right">{metricHeading(l1)}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {versions.map((v) => {
              const serving = v.aliases.includes(info.alias);
              return (
                <TableRow key={v.version} className={cn(serving && "bg-muted/40")}>
                  <TableCell className="pl-4 tabular">
                    <ExternalLink href={mlflowModelVersionLink(mlflow, info.name, v.version)}>v{v.version}</ExternalLink>
                  </TableCell>
                  <TableCell>
                    <span className="flex flex-wrap gap-1">
                      {v.aliases.length ? (
                        v.aliases.map((a) => (
                          <Badge key={a} variant={a === info.alias ? "default" : "outline"}>
                            {a}
                            {a === info.alias ? <span className="sr-only"> (serving)</span> : null}
                          </Badge>
                        ))
                      ) : (
                        <span className="text-muted-foreground">-</span>
                      )}
                    </span>
                  </TableCell>
                  <TableCell>
                    <ExternalLink href={mlflowRunLink(mlflow, v.run_id)} className="font-mono text-xs">
                      {v.run_name ?? v.run_id.slice(0, 12)}
                    </ExternalLink>
                  </TableCell>
                  <TableCell className="font-mono text-xs">{fmtTime(v.created)}</TableCell>
                  <TableCell className="text-xs">{v.status}</TableCell>
                  <TableCell className="text-right tabular">{fmtNum(v.test_ssim_mean, ssim.digits)}</TableCell>
                  <TableCell className="pr-4 text-right tabular">{fmtNum(v.test_l1_k_mean, l1.digits)}</TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      ) : (
        <EmptyState>No registered versions</EmptyState>
      )}
    </Panel>
  );
}
