import Link from "next/link";

import { Panel, Row, Rows, Unavailable } from "@/components/layout/panel";
import { api, errorMessage, type ModelInfo } from "@/lib/api";
import { fmtNum, fmtTime } from "@/lib/format";

/** What is serving right now, and the registry entry it came from. */
export async function ModelInProductionCard() {
  let info: ModelInfo | null = null;
  let error: string | null = null;
  try {
    info = await api<ModelInfo>("/v1/model/info");
  } catch (e) {
    error = errorMessage(e);
  }

  const reg = info?.registry ?? null;
  const ssim = reg?.metrics?.["test/ssim_mean"];

  return (
    <Panel
      title="Model in production"
      id="overview-model"
      actions={
        <Link href="/model" className="text-xs text-primary hover:underline">
          Model card
        </Link>
      }
    >
      {error || !info ? (
        <Unavailable>Model info unavailable: {error ?? "no response"}</Unavailable>
      ) : info.available === false ? (
        <Unavailable>{info.reason ?? info.registry_reason ?? "Model info unavailable"}</Unavailable>
      ) : (
        <Rows>
          <Row label="Name">
            <span className="font-mono text-xs">{info.name ?? "-"}</span>
          </Row>
          <Row label="Alias">{info.alias ?? "-"}</Row>
          {reg ? (
            <>
              <Row label="Registry version">
                <span className="tabular">v{reg.version}</span>
              </Row>
              <Row label="Run">
                <span className="font-mono text-xs">{reg.run_name || reg.run_id}</span>
              </Row>
              <Row label="Registered">
                <span className="font-mono text-xs">{fmtTime(reg.created)}</span>
              </Row>
              <Row label="Test SSIM (mean)">
                <span className="tabular">{fmtNum(ssim, 3)}</span>
              </Row>
            </>
          ) : (
            <Row label="Registry">
              <span className="text-ink-muted">{info.registry_reason ?? "not registered"}</span>
            </Row>
          )}
          <Row label="Serving backend">
            <span className="font-mono text-xs">{info.serving?.backend ?? "-"}</span>
          </Row>
          <Row label="Device">{info.serving?.device ?? "-"}</Row>
          <Row label="Baseline latency">
            <span className="tabular">
              {info.serving?.latency_baseline_ms != null
                ? `${fmtNum(info.serving.latency_baseline_ms, 1)} ms`
                : "-"}
            </span>
          </Row>
        </Rows>
      )}
    </Panel>
  );
}
