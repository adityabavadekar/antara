import { CircleAlert, CircleCheck, CircleMinus, LoaderCircle, TriangleAlert } from "lucide-react";

import { cn } from "@/lib/utils";

export type Tone = "good" | "bad" | "warn" | "neutral" | "pending";

const ICONS = {
  good: CircleCheck,
  bad: CircleAlert,
  warn: TriangleAlert,
  neutral: CircleMinus,
  pending: LoaderCircle,
} as const;

/** Quality status as icon, text and colour together, never colour alone. */
export function Status({
  tone,
  children,
  className,
  bare,
}: {
  tone: Tone;
  children: React.ReactNode;
  className?: string;
  /** Inline text form without the box, for dense lines such as the notice line. */
  bare?: boolean;
}) {
  const Icon = ICONS[tone];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 text-xs whitespace-nowrap",
        !bare && "border px-1.5 py-0.5",
        tone === "good" && "border-success/40 text-success",
        tone === "bad" && "border-error/40 text-error",
        tone === "warn" && "border-warn/50 text-warn",
        (tone === "neutral" || tone === "pending") && "border-rule text-ink-muted",
        className,
      )}
    >
      <Icon aria-hidden className={cn("size-3.5 shrink-0", tone === "pending" && "motion-safe:animate-spin")} />
      {children}
    </span>
  );
}
