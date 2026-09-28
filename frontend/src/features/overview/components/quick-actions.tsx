import { ArrowRight, Clock, Wand2 } from "lucide-react";
import Link from "next/link";

import { Panel } from "@/components/layout/panel";
import type { CorpusCoverage, Probe } from "@/lib/api";
import { getSensorLabel } from "@/lib/config";
import { fmtTime } from "@/lib/format";
import { cn } from "@/lib/utils";

export async function QuickActions({ coverage, className }: { coverage: Probe<CorpusCoverage>; className?: string }) {
  const sensorLabel = await getSensorLabel();
  const sensors = coverage.state === "ok" && coverage.data.available !== false ? (coverage.data.sensors ?? []) : null;
  const usable = sensors?.filter((s) => (s.frames_local ?? 0) >= 2) ?? [];
  const latest = [...usable].sort((a, b) => (a.last ?? "").localeCompare(b.last ?? "")).at(-1) ?? null;
  const reason = sensors === null ? "Corpus index unavailable" : usable.length === 0 ? "No local frames" : null;

  return (
    <Panel title="Quick actions" id="overview-actions"
      className={className}>
      <ul className="grid gap-3 px-4 pb-4 sm:grid-cols-2">
        <li>
          <Action
            href="/inference"
            icon={Wand2}
            title="Run an interpolation"
            detail="Frame pair, synthesized midpoint, comparison"
            disabledReason={reason}
          />
        </li>
        <li>
          <Action
            href={latest ? `/timeline?sensor=${encodeURIComponent(latest.sensor)}` : "/timeline"}
            icon={Clock}
            title="Latest densified sequence"
            detail={latest ? `${sensorLabel(latest.sensor)}, up to ${fmtTime(latest.last)}` : "Newest local frames"}
            disabledReason={reason}
          />
        </li>
      </ul>
    </Panel>
  );
}

function Action({
  href,
  icon: Icon,
  title,
  detail,
  disabledReason,
}: {
  href: string;
  icon: typeof Wand2;
  title: string;
  detail: string;
  disabledReason: string | null;
}) {
  const body = (
    <>
      <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
        <Icon aria-hidden className="size-4" />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-medium text-foreground">{title}</span>
        <span className="block truncate text-xs text-muted-foreground">{disabledReason ?? detail}</span>
      </span>
      {!disabledReason ? <ArrowRight aria-hidden className="size-4 shrink-0 text-muted-foreground" /> : null}
    </>
  );
  const cls = "flex items-center gap-3 rounded-lg border px-3 py-3";
  if (disabledReason) {
    return (
      <span aria-disabled="true" className={cn(cls, "opacity-60")}>
        {body}
      </span>
    );
  }
  return (
    <Link href={href} className={cn(cls, "hover:bg-muted/50 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none")}>
      {body}
    </Link>
  );
}
