import { CircleAlert, Info, PlugZap } from "lucide-react";

import { cn } from "@/lib/utils";

/** The house data card: a surface bounded by 1px rules, titled by a bar. */
export function Panel({
  title,
  actions,
  className,
  children,
  id,
}: {
  title: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
  children: React.ReactNode;
  id?: string;
}) {
  return (
    <section aria-labelledby={id} className={cn("min-w-0 border border-rule bg-surface", className)}>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-rule px-4 py-3">
        <h2 id={id} className="text-sm font-semibold text-ink">
          {title}
        </h2>
        {actions}
      </div>
      {children}
    </section>
  );
}

export function Rows({ children }: { children: React.ReactNode }) {
  return <dl className="divide-y divide-rule text-sm">{children}</dl>;
}

export function Row({ label, children }: { label: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 px-4 py-2.5">
      <dt className="shrink-0 text-ink-muted">{label}</dt>
      <dd className="min-w-0 text-right break-words text-ink">{children}</dd>
    </div>
  );
}

/** A source that is missing or failed. Shows the cause, not an empty state, since
 *  "API down" and "no data" are different problems. */
export function Unavailable({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <p role="status" className={cn("flex items-start gap-2 px-4 py-3 text-sm text-ink-muted", className)}>
      <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-error" />
      <span>{children}</span>
    </p>
  );
}

/** Scrolls a wide table inside its own box so the page never scrolls sideways. */
export function TableScroll({ children, label }: { children: React.ReactNode; label?: string }) {
  return (
    <div
      className="overflow-x-auto"
      role={label ? "region" : undefined}
      aria-label={label}
      tabIndex={label ? 0 : undefined}
    >
      {children}
    </div>
  );
}

/** Nothing to show yet, but nothing is broken: names what is missing and the action that
 *  resolves it (frontend-features.md, Everywhere). */
export function EmptyState({
  children,
  fix,
  className,
}: {
  children: React.ReactNode;
  fix?: React.ReactNode;
  className?: string;
}) {
  return (
    <div role="status" className={cn("flex items-start gap-2 px-4 py-3 text-sm text-ink-muted", className)}>
      <Info aria-hidden className="mt-0.5 size-4 shrink-0 text-primary" />
      <div className="min-w-0">
        <p>{children}</p>
        {fix ? <p className="mt-1 text-xs">Fix: {fix}</p> : null}
      </div>
    </div>
  );
}

/** The API answered but does not have this route yet: a version gap, not an outage. */
export function NeedsApi({
  endpoint,
  contract = "v2",
  className,
}: {
  endpoint: string;
  contract?: string;
  className?: string;
}) {
  return (
    <div role="status" className={cn("flex items-start gap-2 px-4 py-3 text-sm text-ink-muted", className)}>
      <PlugZap aria-hidden className="mt-0.5 size-4 shrink-0 text-warn" />
      <p className="min-w-0">
        Needs API {contract}: <span className="font-mono text-xs">{endpoint}</span> is not served by this API
        (404). Fix: deploy an API build that implements contract {contract}.
      </p>
    </div>
  );
}

/** Renders the right notice for a probe that did not produce usable data, or null when the
 *  data is there and available. `label` names the source in the message. */
export function ProbeNotice({
  result,
  endpoint,
  label,
  contract,
  className,
}: {
  result:
    | { state: "ok"; data: { available?: boolean; reason?: string } }
    | { state: "missing"; message: string }
    | { state: "error"; message: string }
    | null;
  endpoint: string;
  label: string;
  contract?: string;
  className?: string;
}) {
  if (!result) return null;
  if (result.state === "missing") return <NeedsApi endpoint={endpoint} contract={contract} className={className} />;
  if (result.state === "error")
    return (
      <Unavailable className={className}>
        {label} unavailable: {result.message}
      </Unavailable>
    );
  if (result.data.available === false)
    return (
      <Unavailable className={className}>
        {label} unavailable: {result.data.reason ?? "the API reported no data source"}
      </Unavailable>
    );
  return null;
}
