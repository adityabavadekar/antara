import { TimelinePlayer } from "@/features/timeline/components/timeline-player";
import { flatParams, type SearchParams } from "@/features/inference/lib/params";

export const dynamic = "force-dynamic";

export default async function Page({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const sp = await searchParams;
  return (
    <div className="relative p-3 sm:p-4 lg:h-[calc(100svh-3.5rem)] lg:overflow-hidden">
      <TimelinePlayer params={flatParams(sp)} />
    </div>
  );
}
