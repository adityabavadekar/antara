import { Circle, Diamond } from "lucide-react";

import { cn } from "@/lib/utils";

/** Native and interpolated frames differ by shape, text and colour together, so the
 *  distinction survives greyscale and colour-vision deficiency. */
export function FrameKind({ kind, className }: { kind: "native" | "interpolated"; className?: string }) {
  const native = kind === "native";
  const Icon = native ? Circle : Diamond;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 border bg-surface px-1.5 py-0.5 text-[11px] leading-none font-medium whitespace-nowrap",
        native ? "border-primary text-primary" : "border-dashed border-chart-2 text-ink",
        className,
      )}
    >
      <Icon aria-hidden className={cn("size-3", native ? "fill-current" : "text-chart-2")} />
      {native ? "Native" : "Interpolated"}
    </span>
  );
}
