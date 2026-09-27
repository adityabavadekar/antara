import { PageHeader } from "@/components/layout/page-header";
import { InferenceWorkbench } from "@/features/inference/components/inference-workbench";
import { listSensors } from "@/lib/sensors";

export const dynamic = "force-dynamic";

export default async function Page() {
  const { sensors, note } = await listSensors();
  return (
    <>
      <PageHeader title="Inference" description="Interpolate a frame pair and inspect the result" />
      <div className="p-4 sm:p-6">
        <InferenceWorkbench sensors={sensors} sensorNote={note} />
      </div>
    </>
  );
}
