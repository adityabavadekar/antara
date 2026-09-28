import { ExternalLink } from "@/components/layout/external-link";
import { EmptyState, Panel, Row, Rows, TableScroll, Unavailable } from "@/components/layout/panel";
import { Status } from "@/components/layout/status";
import { Badge } from "@/components/ui/badge";
import { mlflowModelVersionLink, mlflowRunLink, type ModelInfo, type ModelVersion, type RegistryEntry } from "@/lib/api";
import { fmtNum, fmtTime } from "@/lib/format";

const KEY_METRICS: { key: string; label: string; digits: number; hint: string }[] = [
  { key: "test/ssim_mean", label: "SSIM", digits: 3, hint: "higher is better" },
  { key: "test/l1_k_mean", label: "L1", digits: 2, hint: "K, lower is better" },
  { key: "test/psnr_mean", label: "PSNR", digits: 2, hint: "dB, higher is better" },
  { key: "test/dice_240k_mean", label: "Dice 240 K", digits: 3, hint: "cloud mask overlap" },
];

export function ModelCardPanel({ info, mlflow }: { info: ModelInfo; mlflow?: string | null }) {
  const reg = info.registry;
  return (
    <Panel
      title="Served version"
      id="model-served"
      actions={
        reg ? (
          <Status tone="good">Registered</Status>
        ) : (
          <Status tone="bad">Registry unavailable</Status>
        )
      }
    >
      <Rows>
        <Row label="Name">
          <span className="font-mono text-xs">{info.name}</span>
        </Row>
        <Row label="Alias">{info.alias}</Row>
        {reg ? (
          <>
            <Row label="Version">
              <ExternalLink
                href={info.mlflow_model_url ?? mlflowModelVersionLink(mlflow, info.name, reg.version)}
                missing="MLflow URL not configured"
                className="tabular"
              >
                v{reg.version}
              </ExternalLink>
            </Row>
            <Row label="Source run">
              <ExternalLink
                href={info.mlflow_run_url ?? mlflowRunLink(mlflow, reg.run_id)}
                missing="MLflow URL not configured"
                className="font-mono text-xs"
              >
                {reg.run_name ?? reg.run_id.slice(0, 12)}
              </ExternalLink>
              <span className="block font-mono text-xs text-ink-muted">{reg.run_id}</span>
            </Row>
            <Row label="Registered">
              <span className="font-mono text-xs">{fmtTime(reg.created)}</span>
            </Row>
          </>
        ) : null}
      </Rows>
      {reg ? (
        <RegistryDetail reg={reg} />
      ) : (
        <Unavailable className="border-t border-rule">
          {info.registry_reason ?? "The registry returned no entry for this alias."}
        </Unavailable>
      )}
    </Panel>
  );
}

function RegistryDetail({ reg }: { reg: RegistryEntry }) {
  const metrics = reg.metrics ?? {};
  const otherMetrics = Object.entries(metrics)
    .filter(([k]) => !KEY_METRICS.some((m) => m.key === k))
    .sort(([a], [b]) => a.localeCompare(b));
  return (
    <>
      <div className="border-t border-rule">
        <h3 className="px-4 pt-3 text-xs text-ink-muted">Test split, mean over sensors and gaps</h3>
        <dl className="grid grid-cols-2 gap-px bg-rule sm:grid-cols-4">
          {KEY_METRICS.map((m) => (
            <div key={m.key} className="bg-surface px-4 py-3">
              <dt className="text-xs text-ink-muted">{m.label}</dt>
              <dd className="mt-0.5 text-lg text-ink tabular">{fmtNum(metrics[m.key], m.digits)}</dd>
              <dd className="text-xs text-ink-muted">{m.hint}</dd>
            </div>
          ))}
        </dl>
      </div>
      <KeyValueDetails title="All test metrics" entries={otherMetrics.map(([k, v]) => [k, fmtNum(v, 4)])} />
      <KeyValueDetails
        title="Training parameters"
        entries={Object.entries(reg.params ?? {}).sort(([a], [b]) => a.localeCompare(b))}
      />
      <KeyValueDetails
        title="Tags"
        entries={Object.entries(reg.tags ?? {})
          .filter(([k]) => !k.startsWith("mlflow."))
          .sort(([a], [b]) => a.localeCompare(b))}
      />
    </>
  );
}

function KeyValueDetails({ title, entries }: { title: string; entries: [string, string][] }) {
  return (
    <details className="border-t border-rule">
      <summary className="cursor-pointer px-4 py-2.5 text-sm text-ink hover:bg-page">
        {title} <span className="text-ink-muted tabular">({entries.length})</span>
      </summary>
      {entries.length ? (
        <div className="max-h-96 overflow-auto border-t border-rule">
          <KeyValueTable entries={entries} caption={title} />
        </div>
      ) : (
        <p className="border-t border-rule px-4 py-2.5 text-sm text-ink-muted">None recorded.</p>
      )}
    </details>
  );
}

function KeyValueTable({ entries, caption }: { entries: [string, string][]; caption: string }) {
  return (
    <table className="w-full text-sm">
      <caption className="sr-only">{caption}</caption>
      <tbody className="divide-y divide-rule">
        {entries.map(([k, v]) => (
          <tr key={k}>
            <th scope="row" className="w-1/2 px-4 py-1.5 text-left align-top font-mono text-xs font-normal break-all text-ink-muted">
              {k}
            </th>
            <td className="px-4 py-1.5 font-mono text-xs break-all text-ink">{v}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Code SHA, sensors and split windows of the run behind the served version. */
export function LineagePanel({
  lineage,
  reason,
  repo,
}: {
  lineage: Record<string, string> | null;
  reason: string | null;
  repo?: string | null;
}) {
  const entries = Object.entries(lineage ?? {}).sort(([a], [b]) => lineageRank(a) - lineageRank(b) || a.localeCompare(b));
  const sha = lineage?.git_sha ?? null;
  return (
    <Panel title="Lineage" id="model-lineage">
      {entries.length ? (
        <>
          {sha ? (
            <Rows>
              <Row label="Code">
                <ExternalLink href={repo && /^[0-9a-f]{7,40}$/i.test(sha) ? `${repo}/tree/${sha}` : null} className="font-mono text-xs">
                  {sha.slice(0, 12)}
                </ExternalLink>
              </Row>
            </Rows>
          ) : null}
          <div className="border-t border-rule">
            <KeyValueTable entries={entries} caption="Lineage of the served model version" />
          </div>
        </>
      ) : (
        <Unavailable>{lineage ? "The run recorded no lineage tags." : (reason ?? "No lineage: the served version has no run.")}</Unavailable>
      )}
      <p className="border-t border-rule px-4 py-2 text-xs text-ink-muted">
        Data version: the DVC revision is pinned in <span className="font-mono">dvc.lock</span> at the commit above;
        the API does not expose it separately.
      </p>
    </Panel>
  );
}

function lineageRank(k: string): number {
  if (k.includes("git")) return 0;
  if (k.includes("sensor")) return 1;
  if (k.includes("window")) return 2;
  return 3;
}

/** Registered versions, newest first, with the aliases each one holds. The version holding
 *  the serving alias is the one in production. */
export function VersionsPanel({
  versions,
  alias,
  name,
  mlflow = null,
}: {
  versions: ModelVersion[];
  alias: string;
  name: string;
  mlflow?: string | null;
}) {
  return (
    <Panel
      title="Promotion history"
      id="model-versions"
      actions={
        <ExternalLink href={mlflow ? `${mlflow.replace(/\/$/, "")}/#/models/${encodeURIComponent(name)}` : null} missing="MLflow URL not configured" className="text-xs">
          Registry in MLflow
        </ExternalLink>
      }
    >
      {versions.length ? (
        <TableScroll label="Registered versions">
          <table className="w-full text-sm">
            <caption className="sr-only">Registered model versions, newest first</caption>
            <thead>
              <tr className="border-b border-rule text-left text-xs text-ink-muted">
                <th scope="col" className="px-4 py-2 font-medium">Version</th>
                <th scope="col" className="px-4 py-2 font-medium">Aliases</th>
                <th scope="col" className="px-4 py-2 font-medium">Run</th>
                <th scope="col" className="px-4 py-2 font-medium">Registered</th>
                <th scope="col" className="px-4 py-2 font-medium">Status</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">SSIM ↑</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">L1 K ↓</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-rule">
              {versions.map((v) => {
                const serving = v.aliases.includes(alias);
                return (
                  <tr key={v.version} className={serving ? "bg-page" : undefined}>
                    <th scope="row" className="px-4 py-2 text-left font-normal whitespace-nowrap tabular">
                      <ExternalLink href={mlflowModelVersionLink(mlflow, name, v.version)}>v{v.version}</ExternalLink>
                      {serving ? (
                        <span className="mt-1 block">
                          <Status tone="good">Serving</Status>
                        </span>
                      ) : v.aliases.some((a) => /challenger|candidate/i.test(a)) ? (
                        <span className="mt-1 block">
                          <Status tone="warn">Awaiting approval</Status>
                        </span>
                      ) : null}
                    </th>
                    <td className="px-4 py-2">
                      <span className="flex flex-wrap gap-1">
                        {v.aliases.length
                          ? v.aliases.map((a) => (
                              <Badge key={a} variant={a === alias ? "default" : "outline"} className="rounded-none">
                                {a}
                                {a === alias ? <span className="sr-only"> (serving)</span> : null}
                              </Badge>
                            ))
                          : <span className="text-ink-muted">-</span>}
                      </span>
                    </td>
                    <td className="px-4 py-2 whitespace-nowrap">
                      <ExternalLink href={mlflowRunLink(mlflow, v.run_id)} className="font-mono text-xs">
                        {v.run_name ?? v.run_id.slice(0, 12)}
                      </ExternalLink>
                      <span className="block font-mono text-xs text-ink-muted">{v.run_id.slice(0, 12)}</span>
                    </td>
                    <td className="px-4 py-2 font-mono text-xs whitespace-nowrap">{fmtTime(v.created)}</td>
                    <td className="px-4 py-2 text-xs">{v.status}</td>
                    <td className="px-4 py-2 text-right tabular">{fmtNum(v.test_ssim_mean, 3)}</td>
                    <td className="px-4 py-2 text-right tabular">{fmtNum(v.test_l1_k_mean, 2)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </TableScroll>
      ) : (
        <EmptyState fix="register a model version (task promote, or the promote-model workflow).">
          No registered versions.
        </EmptyState>
      )}
      <p className="border-t border-rule px-4 py-2 text-xs text-ink-muted">
        Newest first; the version holding @{alias} is serving. Approver and gate result per version are recorded as
        version tags in MLflow and are not listed here yet. Alias assignment times are not kept by the registry.
      </p>
    </Panel>
  );
}

export function ServingPanel({ info }: { info: ModelInfo }) {
  const s = info.serving;
  return (
    <Panel title="Serving" id="model-serving">
      {s ? (
        <Rows>
          <Row label="Backend">
            <span className="font-mono text-xs">{s.backend}</span>
          </Row>
          <Row label="Device">{s.device}</Row>
          <Row label="Checkpoint">
            <span className="font-mono text-xs break-all">{s.checkpoint ?? "none (non-neural backend)"}</span>
          </Row>
          <Row label="Baseline latency">
            <span className="tabular">
              {s.latency_baseline_ms != null ? `${fmtNum(s.latency_baseline_ms, 1)} ms` : "-"}
            </span>
          </Row>
          <Row label="Serves alias">
            <span className="font-mono text-xs">
              {info.name}@{info.alias}
            </span>
          </Row>
        </Rows>
      ) : (
        <Unavailable>The API did not report its serving backend.</Unavailable>
      )}
    </Panel>
  );
}
