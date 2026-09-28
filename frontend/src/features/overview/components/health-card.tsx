"use client";

import { ExternalLink } from "@/components/layout/external-link";
import { EmptyState, Panel, ProbeNotice, Row, Rows } from "@/components/layout/panel";
import { Stat, StatGrid } from "@/components/layout/stat";
import { Status } from "@/components/layout/status";
import type { MonitoringHealth, MonitoringStatus } from "@/lib/api";
import { fmtDuration, fmtNum, fmtPct, sensorLabel } from "@/lib/format";
import { usePoll } from "@/lib/use-poll";

/** Serving health, summary only: Grafana holds the time series and is linked. Polls every
 *  15 s like the notice line, paused while the tab is hidden. */
export function HealthCard({ grafana }: { grafana: string | null }) {
  const health = usePoll<MonitoringHealth>("/v1/monitoring/health", 15_000);
  const mon = usePoll<MonitoringStatus>("/v1/monitoring/status", 15_000);

  const h = health.result?.state === "ok" && health.result.data.available !== false ? health.result.data : null;
  const grafanaUrl = h?.grafana_url ?? grafana;
  const errTone = h?.error_rate == null ? "neutral" : h.error_rate > 0.01 ? "bad" : h.error_rate > 0 ? "warn" : "good";

  const m = mon.result?.state === "ok" ? mon.result.data : null;
  const drifted = (m?.sensors ?? []).filter((s) => s.drifted);

  return (
    <Panel
      title="Health"
      id="overview-health"
      actions={
        <ExternalLink href={grafanaUrl} missing="set ANTARA_GRAFANA_PUBLIC_URL" className="text-xs">
          Detail in Grafana
        </ExternalLink>
      }
    >
      {!health.result ? (
        <p className="px-4 py-3 text-sm text-ink-muted" role="status">
          <Status tone="pending" bare>
            Reading Prometheus
          </Status>
        </p>
      ) : (
        <ProbeNotice result={health.result} endpoint="GET /v1/monitoring/health" label="Prometheus health" />
      )}
      {h ? (
        <StatGrid className="grid-cols-2 border-b border-rule">
          <Stat label={`Request rate (${h.window ?? "5m"})`} value={fmtNum(h.request_rate_rps, 2)} unit="req/s" />
          <Stat label="p99 latency" value={fmtNum(h.latency_p99_ms, 0)} unit="ms" hint={`p50 ${fmtNum(h.latency_p50_ms, 0)} ms`} />
          <Stat
            label="Error rate (5xx)"
            value={fmtPct(h.error_rate, 2)}
            hint={
              <Status tone={errTone} bare>
                {h.error_rate == null ? "no data" : h.error_rate > 0.01 ? "above 1%" : h.error_rate > 0 ? "some errors" : "none"}
              </Status>
            }
          />
          <Stat
            label="Inference p95"
            value={fmtNum(h.inference_p95_ms, 0)}
            unit="ms"
            hint={`uptime ${fmtDuration(h.uptime_s)}`}
          />
        </StatGrid>
      ) : null}
      <Rows>
        <Row label="Drift">
          {m ? (
            drifted.length ? (
              <Status tone="bad">Drifted: {drifted.map((s) => sensorLabel(s.sensor)).join(", ")}</Status>
            ) : !m.available ? (
              <Status tone="neutral">No reference: {m.reason ?? "no frame index"}</Status>
            ) : (m.sensors ?? []).some((s) => s.live) ? (
              <Status tone="good">No drift</Status>
            ) : (
              <Status tone="neutral">No served traffic to test</Status>
            )
          ) : mon.result ? (
            <ProbeNotice result={mon.result} endpoint="GET /v1/monitoring/status" label="Drift status" contract="v1" className="px-0 py-0" />
          ) : (
            <Status tone="pending" bare>
              Checking
            </Status>
          )}
        </Row>
        <Row label="Shadow SSIM trend">
          <Status tone="neutral">Not measured yet</Status>
          <span className="block text-xs text-ink-muted">shadow scoring on high-cadence sensors is not implemented</span>
        </Row>
        <Row label="Served version">
          <span className="font-mono text-xs">{h?.served_model_version ?? "-"}</span>
        </Row>
      </Rows>
      {health.paused ? (
        <EmptyState className="border-t border-rule">Polling paused while this tab is hidden.</EmptyState>
      ) : null}
    </Panel>
  );
}
