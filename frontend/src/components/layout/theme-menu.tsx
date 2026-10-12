"use client";

import { Contrast, Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";
import { useSyncExternalStore } from "react";

import { Button } from "@/components/ui/button";
import { CONTRAST_KEY } from "@/lib/contrast";
import { cn } from "@/lib/utils";

const noopSubscribe = () => () => {};

export function ThemeMenu() {
  const { resolvedTheme, setTheme } = useTheme();
  const mounted = useSyncExternalStore(noopSubscribe, () => true, () => false);
  const dark = mounted && resolvedTheme === "dark";
  const label = dark ? "Switch to light theme" : "Switch to dark theme";
  return (
    <Button variant="ghost" size="icon" className="rounded-full" aria-label={label} title={label} onClick={() => setTheme(dark ? "light" : "dark")}>
      {dark ? <Sun aria-hidden /> : <Moon aria-hidden />}
    </Button>
  );
}

function subscribeContrast(cb: () => void) {
  const obs = new MutationObserver(cb);
  obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-contrast"] });
  return () => obs.disconnect();
}

const readContrast = () => document.documentElement.dataset.contrast === "high";

export function ContrastToggle() {
  const high = useSyncExternalStore(subscribeContrast, readContrast, () => false);
  const label = high ? "Turn off high contrast" : "Turn on high contrast";
  return (
    <Button
      variant="ghost"
      size="icon"
      className={cn("rounded-full", high && "bg-accent text-accent-foreground")}
      aria-label={label}
      aria-pressed={high}
      title={label}
      onClick={() => {
        if (high) delete document.documentElement.dataset.contrast;
        else document.documentElement.dataset.contrast = "high";
        try {
          localStorage.setItem(CONTRAST_KEY, high ? "normal" : "high");
        } catch {}
      }}
    >
      <Contrast aria-hidden />
    </Button>
  );
}
