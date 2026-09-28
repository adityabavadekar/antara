"use client";

import { Check } from "lucide-react";
import { useState } from "react";

import { sensorLabel } from "@/lib/format";
import { setUrlParams } from "@/lib/url-state";
import { cn } from "@/lib/utils";

/** Toggle buttons choosing which sensors are shown; the choice is mirrored into the URL
 *  (`?sensors=a,b`, absent = all) so the view can be shared. */
export function SensorToggles({
  sensors,
  selected,
  onChange,
  param = "sensors",
  label = "Sensors shown",
}: {
  sensors: string[];
  selected: string[];
  onChange: (next: string[]) => void;
  param?: string;
  label?: string;
}) {
  function toggle(s: string) {
    const on = selected.includes(s);
    // Never allow an empty selection: turning off the last sensor is refused, not blank.
    if (on && selected.length === 1) return;
    const next = on ? selected.filter((x) => x !== s) : sensors.filter((x) => x === s || selected.includes(x));
    onChange(next);
    setUrlParams({ [param]: next.length === sensors.length ? null : next });
  }
  return (
    <div role="group" aria-label={label} className="flex flex-wrap items-center gap-2">
      <span className="text-xs text-ink-muted">{label}</span>
      {sensors.map((s) => {
        const on = selected.includes(s);
        const last = on && selected.length === 1;
        return (
          <button
            key={s}
            type="button"
            aria-pressed={on}
            aria-disabled={last || undefined}
            title={last ? "At least one sensor must stay selected" : undefined}
            onClick={() => toggle(s)}
            className={cn(
              "inline-flex items-center gap-1.5 border px-2.5 py-1 text-xs",
              on ? "border-primary bg-primary text-primary-foreground" : "border-rule bg-surface text-ink hover:bg-page",
              last && "cursor-not-allowed",
            )}
          >
            <Check aria-hidden className={cn("size-3.5", !on && "invisible")} />
            {sensorLabel(s)}
          </button>
        );
      })}
    </div>
  );
}

/** Server-rendered panels, one per sensor, filtered on the client by `SensorToggles`. */
export function SensorFilteredPanels({
  sensors,
  initial,
  panels,
  className,
}: {
  sensors: string[];
  initial: string[];
  panels: { sensor: string; node: React.ReactNode }[];
  className?: string;
}) {
  const valid = initial.filter((s) => sensors.includes(s));
  const [selected, setSelected] = useState(valid.length ? valid : sensors);
  return (
    <div className="space-y-3">
      <SensorToggles sensors={sensors} selected={selected} onChange={setSelected} />
      <div className={className}>
        {panels
          .filter((p) => selected.includes(p.sensor))
          .map((p) => (
            <div key={p.sensor} className="min-w-0">
              {p.node}
            </div>
          ))}
      </div>
    </div>
  );
}
