import { PageHeader } from "@/components/layout/page-header";
import { HealthCard } from "@/features/overview/components/health-card";
import { nav } from "@/lib/nav";

export default function Page() {
  return (
    <>
      <PageHeader
        title="Overview"
        description="Model in production, pipeline state, health, recent activity"
      />
      <div className="grid gap-4 p-6 lg:grid-cols-2">
        <HealthCard />
        <section className="border border-rule bg-surface">
          <h2 className="border-b border-rule px-4 py-3 text-sm font-semibold text-ink">
            Sections
          </h2>
          <ul className="divide-y divide-rule text-sm">
            {nav.slice(1).map(({ title, description }) => (
              <li key={title} className="px-4 py-2.5">
                <span className="text-ink">{title}</span>
                <span className="mt-0.5 block text-ink-muted">{description}</span>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </>
  );
}
