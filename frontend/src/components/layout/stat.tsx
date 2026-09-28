import { cn } from "@/lib/utils";

/** One headline number with its unit and a short qualifier: a stat tile, not a chart. */
export function Stat({
  label,
  value,
  unit,
  hint,
  className,
}: {
  label: React.ReactNode;
  value: React.ReactNode;
  unit?: string;
  hint?: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("min-w-0 bg-surface px-4 py-3", className)}>
      <dt className="text-xs text-ink-muted">{label}</dt>
      <dd className="mt-0.5 text-lg leading-tight text-ink tabular">
        {value}
        {unit ? <span className="ml-1 text-xs text-ink-muted">{unit}</span> : null}
      </dd>
      {hint ? <dd className="mt-0.5 text-xs text-ink-muted">{hint}</dd> : null}
    </div>
  );
}

/** Tiles separated by 1px rules. */
export function StatGrid({ children, className }: { children: React.ReactNode; className?: string }) {
  return <dl className={cn("grid gap-px bg-rule", className)}>{children}</dl>;
}
