import { Activity, Database, HardDrive, Layers } from "lucide-react";

import { StatCard } from "@/components/layout/stat";
import { Findings } from "@/components/findings";
import { OverviewPlots } from "@/features/overview/components/overview-plots";
import { StormWatchCard } from "@/features/overview/components/storm-watch-card";
import { probe, type CorpusCoverage, type Insights, type ModelInfo } from "@/lib/api";
import { getMetricSpecs } from "@/lib/config";
import { fmtInt, fmtNum, fmtTime } from "@/lib/format";

export default async function Page() {
  const [info, coverage, insights] = await Promise.all([
    probe<ModelInfo>("/v1/model/info"),
    probe<CorpusCoverage>("/v1/corpus/coverage"),
    probe<Insights>("/v1/insights"),
  ]);
  const ins = insights.state === "ok" ? insights.data : null;
  const model = info.state === "ok" && info.data.available !== false && info.data.name ? info.data : null;
  const reg = model?.registry ?? null;
  const cov = coverage.state === "ok" && coverage.data.available !== false ? coverage.data.sensors ?? [] : null;
  const total = cov?.reduce((n, s) => n + (s.frames ?? 0), 0) ?? null;
  const local = cov?.reduce((n, s) => n + (s.frames_local ?? 0), 0) ?? null;
  const newest = cov?.map((s) => s.last).filter((t): t is string => Boolean(t)).sort().at(-1) ?? null;
  const floor = model?.card?.promotion_floor?.min_value ?? null;
  const ssim = reg?.metrics?.["test/ssim_mean"];
  const [ssimSpec, l1Spec] = await getMetricSpecs("ssim", "l1_k");

  return (
    <>
      <div className="space-y-4 p-4 sm:p-6">
        <a href="/inference" className="flex items-center gap-5 rounded-xl border bg-card p-3 shadow-sm hover:border-primary">
          <img src="/recordings/midpoint.png" className="size-24 rounded-lg object-cover" alt="Reconstructed INSAT-3DS midpoint" />
          <div><h2 className="font-semibold text-lg">Explore frame interpolation →</h2>
          <p className="text-sm text-muted-foreground">Compare recorded predictions with observed satellite frames. All data is historical.</p></div>
        </a>
        <Findings items={ins ? [...ins.model.slice(0, 3), ...ins.corpus.filter((i) => i.tone === "warn")] : null} title={ins?.run_name ? `Findings for ${ins.run_name}` : "Findings"} />
        <dl className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <StatCard
            label="Served model"
            value={reg ? `v${reg.version}` : "-"}
            hint={model ? `${model.name}@${model.alias}` : "Unavailable"}
            icon={Layers}
          />
          <StatCard
            label={`Test ${ssimSpec.label}`}
            value={fmtNum(ssim, ssimSpec.digits)}
            hint={
              floor != null
                ? `Floor ${fmtNum(floor, ssimSpec.digits)}`
                : `${l1Spec.label} ${fmtNum(reg?.metrics?.["test/l1_k_mean"], l1Spec.digits)} ${l1Spec.unit}`.trim()
            }
            icon={Activity}
          />
          <StatCard
            label="Frames indexed"
            value={fmtInt(total)}
            hint={cov ? `${cov.length} sensors` : "Unavailable"}
            icon={Database}
          />
          <StatCard label="Frames in snapshot" value={fmtInt(local)} hint={newest ? `Newest ${fmtTime(newest)}` : undefined} icon={HardDrive} />
        </dl>
        <StormWatchCard />
        <OverviewPlots info={model} coverage={coverage.state === "ok" ? coverage.data : null} />
        <footer className="space-y-1 border-t pt-4 text-sm text-muted-foreground">
          <p>INSAT-3DS and INSAT-3DR · Data Source MOSDAC/SAC/ISRO. <a className="underline" href="https://mosdac.gov.in">https://mosdac.gov.in</a></p>
          <p>GOES-19 · <a className="underline" href="https://registry.opendata.aws/noaa-goes/">NOAA</a> · Himawari-9 · <a className="underline" href="https://registry.opendata.aws/noaa-himawari/">JMA via NOAA</a></p>
        </footer>
      </div>
    </>
  );
}
