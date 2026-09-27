import Link from "next/link";

import { PageHeader } from "@/components/layout/page-header";
import { HealthCard } from "@/features/overview/components/health-card";
import { ModelInProductionCard } from "@/features/overview/components/model-card";
import { MonitoringCard } from "@/features/overview/components/monitoring-card";
import { nav } from "@/lib/nav";

// Every card reads the live API, so the page renders per request, never at build time.
export const dynamic = "force-dynamic";

export default function Page() {
  return (
    <>
      <PageHeader
        title="Overview"
        description="Model in production, pipeline state, health, recent activity"
      />
      <div className="grid gap-4 p-4 sm:p-6 lg:grid-cols-2">
        <ModelInProductionCard />
        <HealthCard />
        <MonitoringCard />
        <section className="border border-rule bg-surface lg:col-span-2">
          <h2 className="border-b border-rule px-4 py-3 text-sm font-semibold text-ink">
            Sections
          </h2>
          <ul className="grid divide-y divide-rule text-sm sm:grid-cols-2 sm:divide-y-0">
            {nav.slice(1).map(({ title, href, description }) => (
              <li key={title} className="border-rule px-4 py-2.5 sm:border-b">
                <Link href={href} className="text-primary hover:underline">
                  {title}
                </Link>
                <span className="mt-0.5 block text-ink-muted">{description}</span>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </>
  );
}
