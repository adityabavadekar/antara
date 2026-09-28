import { PageHeader } from "@/components/layout/page-header";
import { InferenceWorkbench } from "@/features/inference/components/inference-workbench";
import { flatParams, type SearchParams } from "@/features/inference/lib/params";

export const dynamic = "force-dynamic";

export default async function Page({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const sp = await searchParams;
  return (
    <>
      <PageHeader title="Inference" description="Interpolate a frame pair from the corpus or an upload" />
      <div className="p-4 sm:p-6">
        <InferenceWorkbench params={flatParams(sp)} />
      </div>
    </>
  );
}
