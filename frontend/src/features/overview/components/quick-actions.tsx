import { Clock, Wand2 } from "lucide-react";
import Link from "next/link";

import { Panel } from "@/components/layout/panel";
import type { CorpusCoverage, Probe } from "@/lib/api";
import { fmtTime, sensorLabel } from "@/lib/format";

/** The two things an operator does next. Disabled with the reason when no local frames exist. */
export function QuickActions({ coverage }: { coverage: Probe<CorpusCoverage> }) {
  const sensors = coverage.state === "ok" && coverage.data.available !== false ? (coverage.data.sensors ?? []) : null;
  const usable = sensors?.filter((s) => (s.frames_local ?? 0) >= 2) ?? [];
  // Latest densified sequence: the sensor whose local frames reach furthest forward.
  const latest = [...usable].sort((a, b) => (a.last ?? "").localeCompare(b.last ?? "")).at(-1) ?? null;
  const reason =
    sensors === null
      ? "the corpus index could not be read, so there is no way to know which frames exist"
      : usable.length === 0
        ? "no sensor has two local frames; copy .h5 files next to frames/<sensor>/index.csv"
        : null;

  return (
    <Panel title="Quick actions" id="overview-actions">
      <ul className="grid gap-px bg-rule sm:grid-cols-2">
        <li className="bg-surface">
          <Action
            href="/inference"
            icon={<Wand2 aria-hidden className="size-5 shrink-0 text-primary" />}
            title="Run an interpolation"
            detail="Pick a frame pair, synthesize the midpoint, compare against truth and the linear blend."
            disabledReason={reason}
          />
        </li>
        <li className="bg-surface">
          <Action
            href={latest ? `/timeline?sensor=${encodeURIComponent(latest.sensor)}` : "/timeline"}
            icon={<Clock aria-hidden className="size-5 shrink-0 text-primary" />}
            title="Open the latest densified sequence"
            detail={
              latest
                ? `${sensorLabel(latest.sensor)}, frames up to ${fmtTime(latest.last)}.`
                : "The newest local frames with synthesized frames between them."
            }
            disabledReason={reason}
          />
        </li>
      </ul>
    </Panel>
  );
}

function Action({
  href,
  icon,
  title,
  detail,
  disabledReason,
}: {
  href: string;
  icon: React.ReactNode;
  title: string;
  detail: string;
  disabledReason: string | null;
}) {
  const body = (
    <>
      {icon}
      <span className="min-w-0">
        <span className="block text-sm font-semibold">{title}</span>
        <span className="mt-0.5 block text-xs text-ink-muted">{detail}</span>
        {disabledReason ? <span className="mt-1 block text-xs text-ink-muted">Unavailable: {disabledReason}.</span> : null}
      </span>
    </>
  );
  if (disabledReason) {
    return (
      <span aria-disabled="true" className="flex items-start gap-3 px-4 py-3 text-ink-muted">
        {body}
      </span>
    );
  }
  return (
    <Link href={href} className="flex items-start gap-3 px-4 py-3 text-primary hover:bg-page">
      {body}
    </Link>
  );
}
