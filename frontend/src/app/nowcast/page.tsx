import { NowcastView } from "@/features/nowcast/components/nowcast-view";

export const dynamic = "force-dynamic";

export default async function Page({ searchParams }: { searchParams: Promise<{ region?: string }> }) {
  const { region } = await searchParams;
  return (
    <div className="relative p-3 sm:p-4 lg:h-[calc(100svh-3.5rem)] lg:overflow-hidden">
      <NowcastView initialRegion={region} />
    </div>
  );
}
