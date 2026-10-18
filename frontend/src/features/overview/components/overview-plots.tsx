import { Panel } from "@/components/layout/panel";
import { SeriesChart } from "@/features/corpus/components/series-chart";
import { DegradationChart } from "@/features/evaluation/components/degradation-chart";
import { ssimDomain } from "@/features/evaluation/analysis";
import type { Cell } from "@/features/evaluation/analysis";
import type { CorpusCoverage, ModelInfo } from "@/lib/api";
import { getSensorLabel } from "@/lib/config";

export function cellsFromCard(info: ModelInfo | null): Cell[] {
  return (info?.card?.per_sensor ?? []).map((r) => ({
    sensor: r.sensor,
    gap: r.gap_min,
    model: { ssim: r.ssim, l1_k: r.l1_k },
    blend: { ssim: r.blend_ssim, l1_k: r.blend_l1_k },
  }));
}

export async function OverviewPlots({ info, coverage }: { info: ModelInfo | null; coverage: CorpusCoverage | null }) {
  const label = await getSensorLabel();
  const cells = cellsFromCard(info);
  const sensors = [...new Set(cells.map((c) => c.sensor))];
  const domain = ssimDomain(cells);
  const live = (coverage?.sensors ?? []).filter((s) => s.series?.length);
  return (
    <div className="grid gap-4">
      <Panel
        title="Accuracy against gap"
        id="ov-accuracy"
        description="Test SSIM of the served model (solid) and the linear blend (dashed). Hover a gap for values."
      >
        {cells.length ? (
          <div className="grid gap-4 px-4 pb-4 sm:grid-cols-3">
            {sensors.map((s) => (
              <DegradationChart key={s} sensor={s} label={label(s)} cells={cells} domain={domain} />
            ))}
          </div>
        ) : (
          <p className="px-4 pb-4 text-sm text-muted-foreground">No per-sensor test metrics on the served model.</p>
        )}
      </Panel>
      <Panel
        title="Cloud cover over time"
        id="ov-cloud"
        description="Share of each full disk colder than 240 K, per scan. Hover for values; shaded bands are missing scans."
      >
        {live.length ? (
          <div className="grid gap-4 px-4 pb-4 lg:grid-cols-3">
            {live.map((s) => (
              <SeriesChart
                key={s.sensor}
                label={label(s.sensor)}
                points={s.series.map((p) => ({ t: p.t, v: p.cloud_fraction_240k == null ? null : p.cloud_fraction_240k * 100 }))}
                gaps={s.gaps}
                unit="%"
                digits={1}
              />
            ))}
          </div>
        ) : (
          <p className="px-4 pb-4 text-sm text-muted-foreground">No corpus index.</p>
        )}
      </Panel>
    </div>
  );
}
