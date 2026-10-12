"use client";

import { ArrowRight, CloudLightning } from "lucide-react";
import Link from "next/link";

import { useSensorLabel } from "@/components/config-provider";
import { EmptyState, Panel, ProbeNotice } from "@/components/layout/panel";
import { Status } from "@/components/layout/status";
import { kelvinToCelsius } from "@/components/thermal/colormap";
import { flag } from "@/components/thermal/places";
import { Badge } from "@/components/ui/badge";
import { fmtAge, fmtIst, fmtTime } from "@/lib/format";
import { fmtLatLon } from "@/lib/geo";
import { usePoll } from "@/lib/use-poll";
import { cn } from "@/lib/utils";

type Counts = { warning: number; watch: number };
type Cell = {
  time: string;
  severity: "warning" | "watch";
  latlon: [number, number] | null;
  country: { name: string; iso2: string | null } | null;
  area_km2: number;
  min_bt_k: number;
  cooling_k_per_15min: number;
};
type Region = {
  id: string;
  label: string;
  error?: string;
  counts?: Counts;
  latest_counts?: Counts;
  coldest_top_k?: number | null;
  strongest_cooling_k_per_15min?: number | null;
  top?: Cell[];
  window?: { first: string; last: string; steps: number };
};
type StormWatch = { available?: boolean; reason?: string; sensor: string; regions: Region[]; latest: string | null; totals: Counts; model_version: string };

export function StormWatchCard({ sensor = "insat3ds", className }: { sensor?: string; className?: string }) {
  const sensorLabel = useSensorLabel();
  const res = usePoll<StormWatch>(`/v1/nowcast/${sensor}/regions`, 300_000);
  const data = res.result?.state === "ok" ? res.result.data : null;
  const regions = data ? [...data.regions].sort((a, b) => score(b) - score(a)) : [];
  const worst = regions.flatMap((r) => (r.top ?? []).map((c) => ({ ...c, region: r }))).sort((a, b) => a.min_bt_k - b.min_bt_k)[0];

  return (
    <Panel
      id="overview-storm"
      className={className}
      title={
        <span className="flex items-center gap-2">
          <CloudLightning aria-hidden className="size-4 text-primary" />
          Storm watch · {sensorLabel(sensor)}
        </span>
      }
      description={
        data?.latest ? (
          <>
            Latest scan {fmtTime(data.latest)} · {fmtIst(data.latest)} <span className="text-xs">({fmtAge(data.latest)})</span>
          </>
        ) : (
          "Cloud tops cooling fast over each region, from the 15-minute series"
        )
      }
      actions={
        <Link href="/nowcast" className="inline-flex items-center gap-1 text-sm text-primary hover:underline">
          Open nowcast <ArrowRight aria-hidden className="size-3.5" />
        </Link>
      }
    >
      {!res.result ? (
        <p className="px-4 py-3 text-sm" role="status">
          <Status tone="pending" bare>
            Densifying the latest scans for each region
          </Status>
        </p>
      ) : (
        <ProbeNotice result={res.result} endpoint={`GET /v1/nowcast/${sensor}/regions`} label="Storm watch" />
      )}
      {data && !regions.length ? <EmptyState>No regions in view of this sensor</EmptyState> : null}
      {data && regions.length ? (
        <div className="grid gap-4 border-t px-4 py-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          <ul className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
            {regions.map((r) => (
              <li key={r.id}>
                <Link
                  href={`/nowcast?region=${encodeURIComponent(r.id)}`}
                  className={cn(
                    "block rounded-lg border px-3 py-2 text-sm transition-colors hover:bg-muted/50",
                    (r.latest_counts?.warning ?? 0) > 0 && "border-destructive/50 bg-destructive/5",
                  )}
                >
                  <span className="flex items-center justify-between gap-2">
                    <span className="truncate font-medium">{r.label}</span>
                    {r.counts ? (
                      <span className="flex shrink-0 gap-1">
                        <Badge variant={r.counts.warning ? "destructive" : "outline"} className="tabular" title="Warnings in the window">
                          {r.counts.warning}
                        </Badge>
                        <Badge variant="secondary" className="tabular" title="Watches in the window">
                          {r.counts.watch}
                        </Badge>
                      </span>
                    ) : null}
                  </span>
                  <span className="mt-1 block text-xs text-muted-foreground tabular">
                    {r.error
                      ? r.error
                      : r.coldest_top_k != null
                        ? `coldest top ${kelvinToCelsius(r.coldest_top_k).toFixed(0)} °C · cooling ${r.strongest_cooling_k_per_15min} K/15 min`
                        : "No rapidly cooling cells"}
                  </span>
                  {r.latest_counts?.warning ? (
                    <span className="mt-0.5 block text-xs font-medium text-destructive">
                      {r.latest_counts.warning} active in the latest scan
                    </span>
                  ) : null}
                </Link>
              </li>
            ))}
          </ul>
          <div className="rounded-lg border bg-muted/30 px-3 py-2 text-sm">
            <p className="text-xs text-muted-foreground">Across all regions, last {regions[0]?.window?.steps ?? "-"} steps</p>
            <p className="mt-1 flex gap-4">
              <span>
                <span className="text-2xl font-semibold text-destructive tabular">{data.totals.warning}</span> warnings
              </span>
              <span>
                <span className="text-2xl font-semibold tabular">{data.totals.watch}</span> watches
              </span>
            </p>
            {worst ? (
              <div className="mt-3 border-t border-rule pt-2">
                <p className="text-xs text-muted-foreground">Coldest cell</p>
                <p className="mt-0.5">
                  {worst.country ? `${flag(worst.country.iso2)} ${worst.country.name}` : "Over water"} ·{" "}
                  <span className="font-mono text-xs">{fmtLatLon(worst.latlon)}</span>
                </p>
                <p className="text-xs text-muted-foreground tabular">
                  {worst.region.label}, {fmtTime(worst.time).slice(11)} · top {worst.min_bt_k} K ({kelvinToCelsius(worst.min_bt_k).toFixed(0)} °C) · cooling{" "}
                  {worst.cooling_k_per_15min} K/15 min · {worst.area_km2.toLocaleString()} km²
                </p>
              </div>
            ) : null}
            <p className="mt-3 text-xs text-muted-foreground">Boxes and counts come from {data.model_version} frames between native scans.</p>
          </div>
        </div>
      ) : null}
    </Panel>
  );
}

function score(r: Region): number {
  return (r.latest_counts?.warning ?? 0) * 100 + (r.counts?.warning ?? 0) * 10 + (r.counts?.watch ?? 0);
}
