"use client";

import { Contrast } from "lucide-react";
import { useSyncExternalStore } from "react";

import { CONTRAST_KEY } from "@/lib/contrast";
import { cn } from "@/lib/utils";

function subscribe(cb: () => void) {
  const obs = new MutationObserver(cb);
  obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-contrast"] });
  return () => obs.disconnect();
}

const read = () => document.documentElement.dataset.contrast === "high";

/** High-contrast mode: `data-contrast="high"` on <html>, tokens in globals.css. */
export function ContrastToggle() {
  const high = useSyncExternalStore(subscribe, read, () => false);

  function toggle() {
    const next = !high;
    if (next) document.documentElement.dataset.contrast = "high";
    else delete document.documentElement.dataset.contrast;
    try {
      localStorage.setItem(CONTRAST_KEY, next ? "high" : "normal");
    } catch {
      // Storage blocked: the mode still applies for this page view.
    }
  }

  return (
    <button
      type="button"
      onClick={toggle}
      aria-pressed={high}
      className={cn(
        "flex items-center gap-1.5 border border-rule px-2.5 py-1.5 text-xs",
        high ? "bg-primary text-primary-foreground" : "bg-surface text-ink-muted hover:bg-page hover:text-ink",
      )}
    >
      <Contrast aria-hidden className="size-3.5" />
      High contrast
    </button>
  );
}
