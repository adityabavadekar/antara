import { Hourglass } from "lucide-react";
import Link from "next/link";

import { ExternalLink } from "@/components/layout/external-link";
import { EmptyState, Panel, ProbeNotice, Row, Rows } from "@/components/layout/panel";
import { Stat, StatGrid } from "@/components/layout/stat";
import { Status } from "@/components/layout/status";
import { mlflowModelVersionLink, mlflowRunLink, type ModelInfo, type Probe } from "@/lib/api";
import { fmtNum, fmtTime } from "@/lib/format";
import { challengerVersion, servingVersion, type ScoreRow } from "@/lib/model";
import { Scorecard } from "@/features/model/components/scorecard";

/** What is serving right now: name, alias, version, when it was registered, the headline
 *  SSIM and the per-sensor scorecard; and whether a challenger is waiting on approval. */
export function ModelInProductionCard({
  info,
  scores,
  mlflow,
}: {
  info: Probe<ModelInfo>;
  scores: { rows: ScoreRow[]; source: string } | null;
  mlflow: string | null;
}) {
  const shapeOk = info.state !== "ok" || info.data.available === false || Boolean(info.data.name);
  const notice = shapeOk ? (
    <ProbeNotice result={info} endpoint="GET /v1/model/info" label="Model info" contract="v1" />
  ) : (
    <ProbeNotice
      result={{ state: "error", message: "the response does not match contract v1 (no model name); upgrade the API" }}
      endpoint="GET /v1/model/info"
      label="Model info"
    />
  );
  const data = info.state === "ok" && info.data.available !== false && info.data.name ? info.data : null;
  const reg = data?.registry ?? null;
  const serving = data ? servingVersion(data) : null;
  const challenger = data ? challengerVersion(data) : null;
  const ssim = reg?.metrics?.["test/ssim_mean"];
  const l1 = reg?.metrics?.["test/l1_k_mean"];
  const floor = data?.card?.promotion_floor;

  return (
    <Panel
      title="Model in production"
      id="overview-model"
      className="lg:col-span-2"
      actions={
        <Link href="/model" className="text-xs text-primary hover:underline">
          Model card and promotion history
        </Link>
      }
    >
      {notice}
      {data ? (
        <>
          {challenger ? (
            <div role="status" className="flex flex-wrap items-start gap-2 border-b border-warn/50 bg-accent px-4 py-2.5 text-sm">
              <Hourglass aria-hidden className="mt-0.5 size-4 shrink-0 text-warn" />
              <p className="min-w-0 flex-1 text-ink">
                <span className="font-semibold">
                  Challenger v{challenger.version.version} awaiting approval
                </span>{" "}
                (alias <span className="font-mono text-xs">{challenger.alias}</span>, run{" "}
                <span className="font-mono text-xs">{challenger.version.run_name ?? challenger.version.run_id.slice(0, 12)}</span>
                ). Test SSIM {fmtNum(challenger.version.test_ssim_mean, 3)} against {fmtNum(ssim, 3)} serving.
              </p>
              <ExternalLink
                href={mlflowModelVersionLink(mlflow, data.name, challenger.version.version)}
                missing="MLflow URL not configured"
                className="text-xs"
              >
                Review in MLflow
              </ExternalLink>
            </div>
          ) : null}
          <div className="grid lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] lg:divide-x lg:divide-rule">
            <div>
              <StatGrid className="grid-cols-2 border-b border-rule">
                <Stat
                  label="Test SSIM, mean"
                  value={fmtNum(ssim, 3)}
                  hint={
                    floor?.min_value != null ? (
                      ssim != null && ssim >= floor.min_value ? (
                        <Status tone="good" bare>
                          Above floor {fmtNum(floor.min_value, 3)}
                        </Status>
                      ) : (
                        <Status tone="bad" bare>
                          Below floor {fmtNum(floor.min_value, 3)}
                        </Status>
                      )
                    ) : (
                      "higher is better"
                    )
                  }
                />
                <Stat label="Test L1, mean" value={fmtNum(l1, 2)} unit="K" hint="lower is better" />
              </StatGrid>
              <Rows>
                <Row label="Name">
                  <span className="font-mono text-xs">{data.name}</span>
                </Row>
                <Row label="Alias">
                  <span className="font-mono text-xs">@{data.alias}</span>
                </Row>
                <Row label="Version">
                  {reg ? (
                    <ExternalLink
                      href={data.mlflow_model_url ?? mlflowModelVersionLink(mlflow, data.name, reg.version)}
                      className="tabular"
                    >
                      v{reg.version}
                    </ExternalLink>
                  ) : (
                    <span className="text-ink-muted">{data.registry_reason ?? "not registered"}</span>
                  )}
                </Row>
                <Row label="Registered">
                  <span className="font-mono text-xs">{fmtTime(reg?.created ?? serving?.created)}</span>
                  <span className="block text-xs text-ink-muted">alias assignment time is not recorded</span>
                </Row>
                <Row label="Source run">
                  {reg ? (
                    <ExternalLink
                      href={data.mlflow_run_url ?? mlflowRunLink(mlflow, reg.run_id)}
                      missing="MLflow URL not configured"
                      className="font-mono text-xs"
                    >
                      {reg.run_name || reg.run_id.slice(0, 12)}
                    </ExternalLink>
                  ) : (
                    "-"
                  )}
                </Row>
                <Row label="Serving">
                  <span className="font-mono text-xs">
                    {data.serving ? `${data.serving.backend} · ${data.serving.device}` : "not reported"}
                  </span>
                </Row>
              </Rows>
            </div>
            <div className="border-t border-rule lg:border-t-0">
              <h3 className="border-b border-rule px-4 py-2.5 text-sm text-ink">
                Per-sensor scorecard{" "}
                {scores ? <span className="text-xs text-ink-muted">(test split, from {scores.source})</span> : null}
              </h3>
              {scores?.rows.length ? (
                <Scorecard rows={scores.rows} caption="Test SSIM per sensor and gap for the served model" />
              ) : (
                <EmptyState fix="register the model from a run that logged test/ssim_<sensor>_gap<g> metrics, or upgrade the API to contract v2 for the model card.">
                  No per-sensor test scores for the served version.
                </EmptyState>
              )}
            </div>
          </div>
        </>
      ) : null}
    </Panel>
  );
}
