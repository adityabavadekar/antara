"use client";

import { ExternalLink } from "@/components/layout/external-link";
import { Panel, ProbeNotice, Row, Rows } from "@/components/layout/panel";
import { Stat, StatGrid } from "@/components/layout/stat";
import { Status } from "@/components/layout/status";
import type { MonitoringHealth, MonitoringStatus } from "@/lib/api";
import { useSensorLabel } from "@/components/config-provider";
import { fmtDuration, fmtNum, fmtPct } from "@/lib/format";
import { usePoll } from "@/lib/use-poll";

/** Summary only; Grafana holds the time series and is linked. */
export function HealthCard({ grafana, className }: { grafana: string | null; className?: string }) {
  const sensorLabel = useSensorLabel();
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
      className={className}
      actions={
        grafanaUrl ? (
          <ExternalLink href={grafanaUrl} className="text-sm">
            Grafana
          </ExternalLink>
        ) : null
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
        <StatGrid className="grid-cols-2">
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
      <div className="border-t"><Rows>
        <Row label="Drift">
          {m ? (
            drifted.length ? (
              <Status tone="bad">Drifted: {drifted.map((s) => sensorLabel(s.sensor)).join(", ")}</Status>
            ) : !m.available ? (
              <Status tone="neutral">No reference</Status>
            ) : (m.sensors ?? []).some((s) => s.live) ? (
              <Status tone="good">No drift</Status>
            ) : (
              <Status tone="neutral">No traffic</Status>
            )
          ) : mon.result ? (
            <ProbeNotice result={mon.result} endpoint="GET /v1/monitoring/status" label="Drift status" contract="v1" className="px-0 py-0" />
          ) : (
            <Status tone="pending" bare>
              Checking
            </Status>
          )}
        </Row>
        <Row label="Served version">
          <span className="font-mono text-xs">{h?.served_model_version ?? "-"}</span>
        </Row>
      </Rows></div>
    </Panel>
  );
}
