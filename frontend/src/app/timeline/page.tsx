import { PageHeader } from "@/components/layout/page-header";
import { TimelinePlayer } from "@/features/timeline/components/timeline-player";
import { listSensors } from "@/lib/sensors";

export const dynamic = "force-dynamic";

export default async function Page() {
  const { sensors, note } = await listSensors();
  return (
    <>
      <PageHeader title="Timeline" description="A densified sequence, original against interpolated" />
      <div className="p-4 sm:p-6">
        <TimelinePlayer sensors={sensors} sensorNote={note} />
      </div>
    </>
  );
}
