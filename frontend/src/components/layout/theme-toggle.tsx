"use client";

import { Monitor, Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";
import { useSyncExternalStore } from "react";

import { cn } from "@/lib/utils";

const options = [
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
  { value: "system", label: "System", icon: Monitor },
] as const;

export function ThemeToggle() {
  const { theme, setTheme } = useTheme();
  // The server cannot know the resolved theme, so mark an option current only on the
  // client (server snapshot false, client snapshot true) to avoid a wrong pressed state.
  const mounted = useSyncExternalStore(noopSubscribe, () => true, () => false);

  return (
    <div
      role="group"
      aria-label="Colour theme"
      className="flex border border-rule bg-surface"
    >
      {options.map(({ value, label, icon: Icon }) => {
        const active = mounted && theme === value;
        return (
          <button
            key={value}
            type="button"
            onClick={() => setTheme(value)}
            aria-pressed={active}
            title={label}
            className={cn(
              "flex items-center gap-1.5 px-2.5 py-1.5 text-xs",
              active ? "bg-primary text-primary-foreground" : "text-ink-muted hover:bg-page hover:text-ink",
            )}
          >
            <Icon aria-hidden className="size-3.5" />
            <span className="sr-only sm:not-sr-only">{label}</span>
          </button>
        );
      })}
    </div>
  );
}

function noopSubscribe() {
  return () => {};
}
