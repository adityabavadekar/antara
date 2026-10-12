import { CircleAlert, CircleCheck, Info, Lightbulb } from "lucide-react";

import type { Insight } from "@/lib/api";
import { cn } from "@/lib/utils";

const TONE = {
  good: { icon: CircleCheck, className: "text-success" },
  warn: { icon: CircleAlert, className: "text-warn" },
  info: { icon: Info, className: "text-primary" },
} as const;

/** Statements computed by the API from the served model's metrics and the corpus index. */
export function Findings({ items, title = "Findings" }: { items: Insight[] | null | undefined; title?: string }) {
  if (!items?.length) return null;
  return (
    <section aria-label={title}>
      <h2 className="mb-2 flex items-center gap-1.5 text-sm font-semibold">
        <Lightbulb aria-hidden className="size-4 text-primary" /> {title}
      </h2>
      <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {items.map((i) => {
          const t = TONE[i.tone] ?? TONE.info;
          return (
            <li key={i.id} className="rounded-xl border bg-card p-3 shadow-sm">
              <p className="flex items-center gap-1.5 text-sm font-medium">
                <t.icon aria-hidden className={cn("size-4 shrink-0", t.className)} />
                {i.title}
              </p>
              <p className="mt-1 text-sm text-muted-foreground">{i.text}</p>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
