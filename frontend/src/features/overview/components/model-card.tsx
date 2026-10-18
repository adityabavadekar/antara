import { Hourglass } from "lucide-react";
import Link from "next/link";

import { ExternalLink } from "@/components/layout/external-link";
import { EmptyState, Panel, ProbeNotice, Row, Rows } from "@/components/layout/panel";
import { mlflowModelVersionLink, mlflowRunLink, type ModelInfo, type Probe } from "@/lib/api";
import { getMetricSpecs, getSensorLabel } from "@/lib/config";
import { fmtNum, fmtTime } from "@/lib/format";
import { challengerVersion, servingVersion, type ScoreRow } from "@/lib/model";
import { Scorecard } from "@/features/model/components/scorecard";

export async function ModelInProductionCard({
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
      result={{ state: "error", message: "no model name" }}
      endpoint="GET /v1/model/info"
      label="Model info"
    />
  );
  const data = info.state === "ok" && info.data.available !== false && info.data.name ? info.data : null;
  const reg = data?.registry ?? null;
  const serving = data ? servingVersion(data) : null;
  const challenger = data ? challengerVersion(data) : null;
  const ssim = reg?.metrics?.["test/ssim_mean"];
  const [ssimSpec] = await getMetricSpecs("ssim");
  const sensorLabel = await getSensorLabel();

  return (
    <Panel
      title="Model in production"
      id="overview-model"
      className="lg:col-span-4"
      actions={
        <Link href="/model" className="text-sm text-primary hover:underline">
          Model
        </Link>
      }
    >
      {notice}
      {data ? (
        <>
          {challenger ? (
            <div role="status" className={`mx-4 mb-3 flex flex-wrap items-center gap-2 rounded-lg border px-3 py-2 text-sm ${data.gate && !data.gate.passed ? "border-error/40 bg-error/5" : "border-warn/40 bg-warn/5"}`}>
              <Hourglass aria-hidden className="size-4 shrink-0 text-warn" />
              <p className="min-w-0 flex-1">
                <span className="font-medium">
                  Challenger v{challenger.version.version}
                  {data.gate ? (data.gate.passed ? ": passes the promotion gate, awaiting approval" : ": fails the promotion gate") : " awaiting approval"}
                </span>
                <span className="block text-muted-foreground">
                  Mean {ssimSpec.label} {fmtNum(challenger.version.test_ssim_mean, ssimSpec.digits)} vs{" "}
                  {fmtNum(ssim, ssimSpec.digits)}
                  {data.gate?.regressions?.length
                    ? `; worse on ${data.gate.regressions.map((r) => sensorLabel(r.sensor)).join(", ")}${
                        data.gate.regressions[0]?.gain != null ? ` (${data.gate.regressions[0].gain.toFixed(4)})` : ""
                      }, so it is not promoted`
                    : ""}
                </span>
              </p>
              <ExternalLink href={mlflowModelVersionLink(mlflow, data.name, challenger.version.version)} className="text-sm">
                Review
              </ExternalLink>
            </div>
          ) : null}
          <div className="grid grid-cols-1 border-t 2xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] 2xl:divide-x">
            <div>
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
                    <span className="text-ink-muted">{data.registry_reason ?? "Not registered"}</span>
                  )}
                </Row>
                <Row label="Registered">
                  <span className="font-mono text-xs">{fmtTime(reg?.created ?? serving?.created)}</span>
                </Row>
                <Row label="Source run">
                  {reg ? (
                    <ExternalLink
                      href={data.mlflow_run_url ?? mlflowRunLink(mlflow, reg.run_id)}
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
                    {data.serving ? `${data.serving.backend} · ${data.serving.device}` : "-"}
                  </span>
                </Row>
              </Rows>
            </div>
            <div className="border-t 2xl:border-t-0">
              <h3 className="border-b px-4 py-2.5 text-sm font-medium">Test SSIM per sensor and gap</h3>
              {scores?.rows.length ? (
                <Scorecard rows={scores.rows} caption="Test SSIM per sensor and gap for the served model" />
              ) : (
                <EmptyState>No per-sensor scores</EmptyState>
              )}
            </div>
          </div>
        </>
      ) : null}
    </Panel>
  );
}
