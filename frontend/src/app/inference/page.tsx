import { PageHeader } from "@/components/layout/page-header";
import { InferenceWorkbench } from "@/features/inference/components/inference-workbench";
import { flatParams, type SearchParams } from "@/features/inference/lib/params";
import { listSensors } from "@/lib/sensors";

export const dynamic = "force-dynamic";

export default async function Page({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const [{ sensors, note }, sp] = await Promise.all([listSensors(), searchParams]);
  return (
    <>
      <PageHeader title="Inference" description="Interpolate a frame pair from the corpus or an upload, and inspect the result" />
      <div className="p-4 sm:p-6">
        <InferenceWorkbench sensors={sensors} sensorNote={note} params={flatParams(sp)} />
      </div>
    </>
  );
}
