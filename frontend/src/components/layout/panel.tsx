import { CircleAlert } from "lucide-react";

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
