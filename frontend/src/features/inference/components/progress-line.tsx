import { Loader2 } from "lucide-react";

import { cn } from "@/lib/utils";

/** Progress for a long action. Determinate when `fraction` is known (a real byte count),
 *  otherwise a labelled busy line with elapsed time, never a fake percentage. */
export function ProgressLine({
  label,
  fraction,
  className,
}: {
  label: string;
  fraction: number | null;
  className?: string;
}) {
  const pct = fraction === null ? null : Math.round(Math.min(1, Math.max(0, fraction)) * 100);
  return (
    <div className={cn("space-y-1.5", className)}>
      <p className="flex items-center gap-2 text-xs text-ink">
        <Loader2 aria-hidden className="size-3.5 shrink-0 animate-spin motion-reduce:animate-none" />
        <span>{label}</span>
      </p>
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct ?? undefined}
        aria-valuetext={pct === null ? "in progress, duration unknown" : `${pct}%`}
        className="h-1.5 w-full overflow-hidden border border-rule bg-page"
      >
        {pct === null ? (
          <div className="h-full w-full bg-[repeating-linear-gradient(90deg,var(--color-primary)_0_6px,transparent_6px_12px)] opacity-40" />
        ) : (
          <div className="h-full bg-primary" style={{ width: `${pct}%` }} />
        )}
      </div>
    </div>
  );
}
