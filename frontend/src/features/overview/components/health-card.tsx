import { CircleAlert, CircleCheck } from "lucide-react";

import { API_BASE, api, type Health } from "@/lib/api";

/** The only route backed by a real endpoint today. Renders the failure rather than an
 *  empty state, since "API down" and "no data" are different problems. */
export async function HealthCard() {
  let health: Health | null = null;
  let error: string | null = null;

  try {
    health = await api<Health>("/health");
  } catch (e) {
    error = e instanceof Error ? e.message : "unreachable";
  }

  const ok = health?.status === "ok";

  return (
    <section className="border border-rule bg-surface">
      <h2 className="border-b border-rule px-4 py-3 text-sm font-semibold text-ink">API</h2>
      <dl className="divide-y divide-rule text-sm">
        <Row label="Status">
          <span className="flex items-center gap-1.5">
            {ok ? (
              <CircleCheck aria-hidden className="size-4 text-success" />
            ) : (
              <CircleAlert aria-hidden className="size-4 text-error" />
            )}
            {ok ? "ok" : (error ?? "unavailable")}
          </span>
        </Row>
        <Row label="Version">{health?.version ?? "-"}</Row>
        <Row label="Model">{health?.model_loaded ? health.model_alias : "none loaded"}</Row>
        <Row label="Origin">
          <span className="tabular">{API_BASE}</span>
        </Row>
      </dl>
    </section>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 px-4 py-2.5">
      <dt className="text-ink-muted">{label}</dt>
      <dd className="text-ink">{children}</dd>
    </div>
  );
}
