import { CircleAlert, Info } from "lucide-react";

import { cn } from "@/lib/utils";

/** Content controls its own padding so tables can run edge to edge. */
export function Panel({
  title,
  description,
  actions,
  className,
  children,
  id,
}: {
  title: React.ReactNode;
  description?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
  children: React.ReactNode;
  id?: string;
}) {
  return (
    <section
      aria-labelledby={id}
      className={cn("min-w-0 overflow-hidden rounded-xl border bg-card text-card-foreground shadow-sm", className)}
    >
      <div className="flex flex-wrap items-start justify-between gap-2 px-4 pt-4 pb-3">
        <div className="min-w-0">
          <h2 id={id} className="leading-none font-semibold">
            {title}
          </h2>
          {description ? <p className="mt-1.5 text-sm text-muted-foreground">{description}</p> : null}
        </div>
        {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
      </div>
      {children}
    </section>
  );
}

export function Rows({ children }: { children: React.ReactNode }) {
  return <dl className="divide-y text-sm">{children}</dl>;
}

export function Row({ label, children }: { label: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 px-4 py-2">
      <dt className="shrink-0 text-muted-foreground">{label}</dt>
      <dd className="min-w-0 text-right break-words">{children}</dd>
    </div>
  );
}

/** A source that is missing or failed. Shows the cause, since "API down" and "no data" differ. */
export function Unavailable({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <p role="status" className={cn("flex items-start gap-2 px-4 py-3 text-sm text-muted-foreground", className)}>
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

/** Nothing to show, but nothing is broken: one short neutral line. */
export function EmptyState({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <p role="status" className={cn("flex items-center gap-2 px-4 py-3 text-sm text-muted-foreground", className)}>
      <Info aria-hidden className="size-4 shrink-0" />
      <span className="min-w-0">{children}</span>
    </p>
  );
}

/** The API answered but does not have this route: a version gap, not an outage. */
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
    <EmptyState className={className}>
      Needs API {contract}: <span className="font-mono text-xs">{endpoint}</span>
    </EmptyState>
  );
}

/** The right notice for a probe without usable data, or null when the data is there. */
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
        {label} unavailable{result.data.reason ? `: ${result.data.reason}` : ""}
      </Unavailable>
    );
  return null;
}
