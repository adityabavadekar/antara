import { CircleAlert, CircleCheck, CircleMinus } from "lucide-react";

import { cn } from "@/lib/utils";

/** Quality status as icon, text and colour together, never colour alone. */
export function Status({
  tone,
  children,
  className,
}: {
  tone: "good" | "bad" | "neutral";
  children: React.ReactNode;
  className?: string;
}) {
  const Icon = tone === "good" ? CircleCheck : tone === "bad" ? CircleAlert : CircleMinus;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 border px-1.5 py-0.5 text-xs whitespace-nowrap",
        tone === "good" && "border-success/40 text-success",
        tone === "bad" && "border-error/40 text-error",
        tone === "neutral" && "border-rule text-ink-muted",
        className,
      )}
    >
      <Icon aria-hidden className="size-3.5" />
      {children}
    </span>
  );
}
