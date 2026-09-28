"use client";

import { Pause, RefreshCw } from "lucide-react";

import { Status, type Tone } from "@/components/layout/status";
import { API_BASE, type Health, type MonitoringStatus } from "@/lib/api";
import { sensorLabel } from "@/lib/format";
import { usePoll } from "@/lib/use-poll";

const POLL_MS = 15_000;

/** The notice line under the nav: live pipeline status on every route. Polls /health and
 *  /v1/monitoring/status every 15 s, paused while the tab is hidden. The spoken summary is
 *  a separate live region that changes only when the state does, so a screen reader is not
 *  interrupted every poll. */
export function NoticeLine() {
  const health = usePoll<Health>("/health", POLL_MS);
  const mon = usePoll<MonitoringStatus>("/v1/monitoring/status", POLL_MS);

  const h = health.result;
  const apiTone: Tone = !h ? "pending" : h.state === "ok" && h.data.status === "ok" ? "good" : "bad";
  const apiText = !h
    ? "Checking API"
    : h.state === "ok"
      ? h.data.status === "ok"
        ? "API up"
        : `API degraded (${h.data.status})`
      : "API down";

  const served =
    h?.state === "ok"
      ? h.data.model_loaded
        ? (h.data.model_version ?? h.data.model_alias)
        : "no model loaded"
      : null;

  const m = mon.result;
  let driftTone: Tone = "pending";
  let driftText = "Checking drift";
  let retrainText: string | null = null;
  if (m?.state === "ok") {
    const drifted = (m.data.sensors ?? []).filter((s) => s.drifted).map((s) => sensorLabel(s.sensor));
    const withTraffic = (m.data.sensors ?? []).filter((s) => s.live).length;
    if (drifted.length) {
      driftTone = "bad";
      driftText = `Drift: ${drifted.join(", ")}`;
    } else if (!m.data.available) {
      driftTone = "neutral";
      driftText = "Drift: no reference";
    } else if (withTraffic === 0) {
      driftTone = "neutral";
      driftText = "Drift: no traffic yet";
    } else {
      driftTone = "good";
      driftText = "No drift";
    }
    if (m.data.retrain) retrainText = m.data.retrain.trigger ? "Retrain triggered" : "No retrain due";
  } else if (m) {
    driftTone = m.state === "missing" ? "neutral" : "bad";
    driftText = m.state === "missing" ? "Drift: needs /v1/monitoring/status" : "Drift status unavailable";
  }

  const updated = health.updatedAt ? new Date(health.updatedAt).toISOString().slice(11, 19) + "Z" : null;
  const spoken = [apiText, served ? `serving ${served}` : null, driftText, retrainText].filter(Boolean).join(". ");

  return (
    <div className="border-b border-rule bg-surface print-hidden">
      <div className="mx-auto flex max-w-screen-2xl flex-wrap items-center gap-x-4 gap-y-1 px-4 py-1.5 text-xs sm:px-6">
        <span className="font-semibold text-ink">Pipeline status</span>
        <Status tone={apiTone} bare>
          {apiText}
        </Status>
        {served ? (
          <span className="text-ink-muted">
            Serving <span className="font-mono text-ink">{served}</span>
          </span>
        ) : null}
        <Status tone={driftTone} bare>
          {driftText}
        </Status>
        {retrainText ? (
          <Status tone={m?.state === "ok" && m.data.retrain?.trigger ? "warn" : "neutral"} bare>
            {retrainText}
          </Status>
        ) : null}
        <span className="ml-auto flex items-center gap-2 text-ink-muted">
          {health.paused ? (
            <span className="inline-flex items-center gap-1">
              <Pause aria-hidden className="size-3" /> Paused while tab hidden
            </span>
          ) : updated ? (
            <span className="font-mono">Updated {updated} · every 15 s</span>
          ) : null}
          <button
            type="button"
            onClick={() => {
              health.refresh();
              mon.refresh();
            }}
            className="inline-flex items-center gap-1 px-1 py-0.5 text-primary hover:underline"
            title={`Re-check ${API_BASE}`}
          >
            <RefreshCw aria-hidden className="size-3" />
            Refresh
          </button>
        </span>
        <span role="status" aria-live="polite" className="sr-only">
          {h ? spoken : ""}
        </span>
      </div>
    </div>
  );
}
