"use client";

import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { cn } from "@/lib/utils";

/** A shadcn Select with a visible label bound to its trigger. */
export function LabeledSelect({
  id,
  label,
  value,
  onValueChange,
  options,
  disabled,
  placeholder,
  className,
  triggerClassName,
}: {
  id: string;
  label: string;
  value: string | undefined;
  onValueChange: (v: string) => void;
  options: { value: string; label: string }[];
  disabled?: boolean;
  placeholder?: string;
  className?: string;
  triggerClassName?: string;
}) {
  return (
    <div className={cn("flex min-w-0 flex-col gap-1", className)}>
      <label htmlFor={id} className="text-xs text-ink-muted">
        {label}
      </label>
      <Select value={value} onValueChange={onValueChange} disabled={disabled}>
        <SelectTrigger id={id} className={cn("w-full min-w-0 bg-surface", triggerClassName)}>
          {/* Explicit label so the server render and first paint show the value too. */}
          <SelectValue placeholder={placeholder}>
            {options.find((o) => o.value === value)?.label}
          </SelectValue>
        </SelectTrigger>
        <SelectContent position="popper" className="max-h-80">
          {options.map((o) => (
            <SelectItem key={o.value} value={o.value}>
              {o.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}
