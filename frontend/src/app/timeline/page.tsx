import { PageHeader } from "@/components/layout/page-header";
import { TimelinePlayer } from "@/features/timeline/components/timeline-player";
import { flatParams, type SearchParams } from "@/features/inference/lib/params";
import { listSensors } from "@/lib/sensors";

export const dynamic = "force-dynamic";

export default async function Page({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const [{ sensors, note }, sp] = await Promise.all([listSensors(), searchParams]);
  return (
    <>
      <PageHeader title="Timeline" description="A densified sequence, original against interpolated" />
      <div className="p-4 sm:p-6">
        <TimelinePlayer sensors={sensors} sensorNote={note} params={flatParams(sp)} />
      </div>
    </>
  );
}
