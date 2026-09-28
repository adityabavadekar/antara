"use client";

import { Circle, Diamond } from "lucide-react";
import { useEffect, useRef } from "react";

import type { TimelineFrame } from "@/lib/api";
import { fmtClock, fmtTime } from "@/lib/format";
import { cn } from "@/lib/utils";

/** One mark per frame. Native and interpolated differ three ways at once, so the rail reads
 *  in greyscale: shape (filled circle on a tall solid stem against a hollow diamond on a short
 *  dashed stem), a text letter (N / I) and colour. When an interpolated frame is current, its
 *  two source natives carry a "source" label and the span between them is banded. */
export function TickRail({
  frames,
  current,
  sources,
  feeds,
  hiddenKind,
  onSelect,
  onTogglePlay,
  cadenceLabel,
}: {
  frames: TimelineFrame[];
  current: string;
  sources: string[];
  feeds: string[];
  hiddenKind: "interpolated" | null;
  onSelect: (t: string) => void;
  onTogglePlay: () => void;
  cadenceLabel: string;
}) {
  const listRef = useRef<HTMLOListElement>(null);

  // Keep the current tick in view by scrolling the rail only, never the page.
  useEffect(() => {
    const list = listRef.current;
    const item = list?.querySelector<HTMLElement>(`[data-t="${CSS.escape(current)}"]`);
    if (!list || !item) return;
    const left = item.offsetLeft - list.offsetLeft;
    if (left < list.scrollLeft || left + item.offsetWidth > list.scrollLeft + list.clientWidth) {
      list.scrollLeft = left - list.clientWidth / 2 + item.offsetWidth / 2;
    }
  }, [current]);

  const srcIdx = sources.map((t) => frames.findIndex((f) => f.t === t)).filter((i) => i >= 0);
  const band = srcIdx.length === 2 ? [Math.min(...srcIdx), Math.max(...srcIdx)] : null;

  return (
    <div className="border-t border-rule">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 pt-3 text-xs text-ink-muted">
        <span className="font-semibold text-ink">Tick rail</span>
        <span className="inline-flex items-center gap-1">
          <Circle aria-hidden className="size-3 fill-primary text-primary" /> N native, observed
        </span>
        <span className="inline-flex items-center gap-1">
          <Diamond aria-hidden className="size-3 text-chart-2" /> I interpolated, synthesized
        </span>
        <span className="inline-flex items-center gap-1">
          <span aria-hidden className="inline-block h-2.5 w-4 border-b-2 border-ink bg-accent" /> source span
        </span>
      </div>
      <ol
        ref={listRef}
        aria-label="Frames, one mark each"
        className="flex overflow-x-auto px-4 pt-2 pb-3"
      >
        {frames.map((f, i) => {
          const native = f.kind === "native";
          const isCurrent = f.t === current;
          const isSource = sources.includes(f.t);
          const isFeed = feeds.includes(f.t);
          const hidden = hiddenKind === f.kind;
          const inBand = band ? i >= band[0] && i <= band[1] : false;
          const Icon = native ? Circle : Diamond;
          const name = `${native ? "Native" : "Interpolated"} frame ${fmtTime(f.t)}${
            isSource ? ", source of the current frame" : ""
          }${isFeed ? ", made from the current frame" : ""}${hidden ? `, hidden at ${cadenceLabel} cadence` : ""}`;
          return (
            <li key={f.t} data-t={f.t} className={cn("shrink-0", inBand && "bg-accent")}>
              <button
                type="button"
                disabled={hidden}
                tabIndex={isCurrent ? 0 : -1}
                aria-current={isCurrent ? "true" : undefined}
                aria-label={name}
                title={hidden ? `Hidden at ${cadenceLabel} cadence; switch to densified to select it` : name}
                onClick={() => onSelect(f.t)}
                onKeyDown={(e) => {
                  if (e.key === " ") {
                    e.preventDefault();
                    onTogglePlay();
                  }
                }}
                className={cn(
                  "flex w-12 flex-col items-center gap-0.5 border-b-2 border-transparent px-0.5 pt-1 pb-1 outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset motion-safe:transition-colors",
                  isCurrent ? "bg-primary/10" : "hover:bg-page",
                  isSource && "border-ink",
                  hidden && "cursor-not-allowed opacity-35",
                )}
              >
                <span aria-hidden className="flex h-10 flex-col items-center justify-end">
                  <Icon
                    className={cn(
                      "size-3.5 shrink-0",
                      native ? "fill-primary text-primary" : "text-chart-2",
                      isCurrent && "size-4.5",
                    )}
                    strokeWidth={native ? 2 : 2.5}
                  />
                  <span
                    className={cn(
                      "w-0 border-l-2",
                      native ? "h-6 border-primary" : "h-3 border-dashed border-chart-2",
                    )}
                  />
                </span>
                <span
                  aria-hidden
                  className={cn("text-xs leading-none", isCurrent ? "font-bold text-ink" : "text-ink-muted")}
                >
                  {native ? "N" : "I"}
                </span>
                <span
                  aria-hidden
                  className={cn("font-mono text-xs leading-tight tabular", isCurrent ? "font-semibold text-ink" : "text-ink-muted")}
                >
                  {fmtClock(f.t)}
                </span>
                <span aria-hidden className="h-4 text-xs leading-4 font-medium text-ink">
                  {isCurrent ? "now" : isSource ? "source" : ""}
                </span>
              </button>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
