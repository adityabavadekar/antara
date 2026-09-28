"use client";

import { ExternalLink } from "@/components/layout/external-link";
import { EmptyState, Panel, ProbeNotice } from "@/components/layout/panel";
import { Status, type Tone } from "@/components/layout/status";
import type { Activity } from "@/lib/api";
import { fmtTime } from "@/lib/format";
import { usePoll } from "@/lib/use-poll";

const TONE: Record<string, Tone> = { ok: "good", failed: "bad", running: "pending", info: "neutral" };
const WORD: Record<string, string> = { ok: "Succeeded", failed: "Failed", running: "Running", info: "Info" };
const KIND: Record<string, string> = { run: "Run", model_version: "Registered", alias: "Alias" };

/** Promotions, runs and registrations from MLflow, newest first. Refreshed every minute. */
export function ActivityCard() {
  const res = usePoll<Activity>("/v1/activity?limit=12", 60_000);
  const items = res.result?.state === "ok" && res.result.data.available !== false ? (res.result.data.items ?? []) : null;

  return (
    <Panel title="Recent activity" id="overview-activity">
      {!res.result ? (
        <p className="px-4 py-3 text-sm" role="status">
          <Status tone="pending" bare>
            Reading MLflow
          </Status>
        </p>
      ) : (
        <ProbeNotice result={res.result} endpoint="GET /v1/activity" label="Activity" />
      )}
      {items && !items.length ? (
        <EmptyState fix="run a training or evaluation (task train) so MLflow records it.">
          MLflow has no runs or model versions in the experiment yet.
        </EmptyState>
      ) : null}
      {items?.length ? (
        <ol className="divide-y divide-rule text-sm">
          {items.map((it, i) => (
            <li key={`${it.t}-${i}`} className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 px-4 py-2">
              <span className="pt-0.5">
                <Status tone={TONE[it.status] ?? "neutral"} bare>
                  {WORD[it.status] ?? it.status}
                </Status>
              </span>
              <div className="min-w-0">
                <p className="text-ink">
                  {it.link ? <ExternalLink href={it.link}>{it.title}</ExternalLink> : it.title}
                </p>
                <p className="text-xs text-ink-muted">
                  <span className="font-mono">{fmtTime(it.t)}</span> · {KIND[it.kind] ?? it.kind}
                  {it.detail ? ` · ${it.detail}` : ""}
                </p>
              </div>
            </li>
          ))}
        </ol>
      ) : null}
      <p className="border-t border-rule px-4 py-2 text-xs text-ink-muted">
        Ingest runs and validation failures are recorded by Airflow, which the API does not read yet.
      </p>
    </Panel>
  );
}
