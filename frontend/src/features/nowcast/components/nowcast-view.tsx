"use client";

import { CloudLightning, Download, RefreshCw } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { useConfig, useSensorLabel } from "@/components/config-provider";
import { LabeledSelect } from "@/components/layout/labeled-select";
import { Panel, Unavailable } from "@/components/layout/panel";
import { decodeBtArray, kelvinAt, kelvinToCelsius } from "@/components/thermal/colormap";
import { BordersLayer, InView, countryAt, flag, type Places } from "@/components/thermal/places";
import { ProbeSurface, TirCanvas, ZOOM_IDENTITY, type ProbePoint, type ZoomView } from "@/components/thermal/tir-canvas";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { WorkspaceColumns } from "@/features/inference/components/workspace-columns";
import { apiDetail, errorMessage, type BtArray, type ThermalImage } from "@/lib/api";
import { classifyTemperature } from "@/lib/config";
import { fmtAge, fmtIst, fmtTime } from "@/lib/format";
import { fmtLatLon, latLon, type CropGeo } from "@/lib/geo";
import { cn } from "@/lib/utils";

type Alert = {
  time: string;
  from: string;
  severity: "warning" | "watch";
  uses_model_frame: boolean;
  bbox: [number, number, number, number];
  latlon: [number, number] | null;
  country: { name: string; iso2: string | null } | null;
  area_km2: number;
  min_bt_k: number;
  cooling_k_per_15min: number;
};

type Nowcast = {
  sensor: string;
  crop: { row: number; col: number; size: number; frame_shape: [number, number] };
  geo: (CropGeo & { places?: Places | null }) | null;
  thresholds: Record<string, number>;
  window: { first: string; last: string; steps: number };
  latest: { t: string; kind: string; image: ThermalImage; array: BtArray };
  alerts: Alert[];
  counts: { warning: number; watch: number };
  geojson: unknown;
  model_version: string;
};

const FRAMES = [4, 6, 8, 10, 12];

export function NowcastView({ initialRegion }: { initialRegion?: string }) {
  const cfg = useConfig();
  const sensorLabel = useSensorLabel();
  const insat = cfg.sensors.find((s) => s.id === "insat3ds")?.id ?? cfg.sensors[0]?.id ?? "";
  const [sensor, setSensor] = useState(insat);
  const [region, setRegion] = useState<string>(initialRegion ?? "default");
  const [frames, setFrames] = useState(6);
  const [nonce, setNonce] = useState(0);
  const [state, setState] = useState<{ key: string; data: Nowcast | null; error: string | null } | null>(null);
  const [scope, setScope] = useState<"latest" | "all">("all");
  const [selected, setSelected] = useState<number | null>(null);
  const [hovered, setHovered] = useState<number | null>(null);
  const active = hovered ?? selected;

  useEffect(() => {
    if (selected != null) document.getElementById(`nc-alert-${selected}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [selected]);

  const info = cfg.sensors.find((s) => s.id === sensor);
  const regions = info?.regions ?? [];
  const pick = regions.find((r) => r.id === region) ?? null;
  const key = `${sensor}|${region}|${frames}|${nonce}`;

  useEffect(() => {
    let live = true;
    const q = new URLSearchParams({ count: String(frames) });
    if (pick) q.set("latlon", `${pick.lat},${pick.lon}`);
    apiDetail<Nowcast>(`/v1/nowcast/${encodeURIComponent(sensor)}?${q}`)
      .then((data) => live && setState({ key, data, error: null }))
      .catch((e) => live && setState({ key, data: null, error: errorMessage(e) }));
    return () => {
      live = false;
    };
  }, [key, sensor, frames, pick]);

  const loading = state?.key !== key;
  const data = state?.key === key ? state.data : null;
  const shown = useMemo(() => {
    if (!data) return [];
    const list = scope === "latest" ? data.alerts.filter((a) => a.time === data.window.last) : data.alerts;
    return [...list].sort((a, b) => b.time.localeCompare(a.time) || a.cooling_k_per_15min - b.cooling_k_per_15min);
  }, [data, scope]);

  const controls = (
    <div className="space-y-3 p-3">
      <LabeledSelect
        id="nc-sensor"
        label="Sensor"
        value={sensor}
        onValueChange={(v) => {
          setSensor(v);
          setRegion("default");
        }}
        options={cfg.sensors.map((s) => ({ value: s.id, label: sensorLabel(s.id) }))}
      />
      <LabeledSelect
        id="nc-region"
        label="Region"
        value={region}
        onValueChange={setRegion}
        options={[
          { value: "default", label: `${info?.default_region?.label ?? "Frame centre"} (default)` },
          ...regions.filter((r) => r.label !== info?.default_region?.label).map((r) => ({ value: r.id, label: r.label })),
        ]}
      />
      <LabeledSelect
        id="nc-frames"
        label="Latest native scans"
        value={String(frames)}
        onValueChange={(v) => setFrames(Number(v))}
        options={FRAMES.map((n) => ({ value: String(n), label: `${n} scans` }))}
      />
      <Button type="button" variant="outline" className="w-full" onClick={() => setNonce((n) => n + 1)}>
        <RefreshCw aria-hidden /> Refresh
      </Button>
      {data ? (
        <div className="space-y-2 border-t border-rule pt-3 text-sm">
          <p className="flex items-center justify-between">
            <span className="text-muted-foreground">Warnings</span>
            <Badge variant="destructive" className="tabular">{data.counts.warning}</Badge>
          </p>
          <p className="flex items-center justify-between">
            <span className="text-muted-foreground">Watches</span>
            <Badge variant="secondary" className="tabular">{data.counts.watch}</Badge>
          </p>
          <p className="text-xs text-muted-foreground">
            {fmtTime(data.window.first)} to {fmtTime(data.window.last)}, {data.window.steps} steps of 15 min
          </p>
          <p className="text-xs text-muted-foreground">
            Watch: cooling ≥ {data.thresholds.cooling_k_per_15min} K / 15 min below {data.thresholds.max_bt_k} K. Warning: top colder than{" "}
            {data.thresholds.deep_bt_k} K or cooling ≥ {data.thresholds.strong_cooling_k_per_15min} K / 15 min.
          </p>
          {data.geo?.places ? <InView places={data.geo.places} /> : null}
        </div>
      ) : null}
    </div>
  );

  const list = data ? (
    <div>
      <div className="flex items-center justify-between gap-2 border-b border-rule px-3 py-2">
        <div role="radiogroup" aria-label="Alerts shown" className="flex rounded-md border p-0.5 text-xs">
          {(
            [
              ["all", "Whole window"],
              ["latest", "Latest step"],
            ] as const
          ).map(([k, label]) => (
            <button
              key={k}
              type="button"
              role="radio"
              aria-checked={scope === k}
              onClick={() => setScope(k)}
              className={cn("rounded px-2 py-1 whitespace-nowrap", scope === k ? "bg-primary text-primary-foreground" : "text-muted-foreground")}
            >
              {label}
            </button>
          ))}
        </div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => {
            const a = document.createElement("a");
            a.href = URL.createObjectURL(new Blob([JSON.stringify(data.geojson)], { type: "application/geo+json" }));
            a.download = `antara_alerts_${data.sensor}_${data.window.last.replace(/[:]/g, "")}.geojson`;
            a.click();
          }}
        >
          <Download aria-hidden /> GeoJSON
        </Button>
      </div>
      {shown.length ? (
        <ol className="divide-y divide-rule">
          {shown.map((a) => {
            const n = data.alerts.indexOf(a);
            return (
              <li key={n} id={`nc-alert-${n}`}>
                <button
                  type="button"
                  aria-pressed={n === selected}
                  onClick={() => setSelected(n === selected ? null : n)}
                  onMouseEnter={() => setHovered(n)}
                  onMouseLeave={() => setHovered(null)}
                  onFocus={() => setHovered(n)}
                  onBlur={() => setHovered(null)}
                  className={cn(
                    "w-full border-l-2 border-transparent px-3 py-2 text-left text-sm hover:bg-muted/50",
                    n === active && "border-primary bg-primary/10",
                  )}
                >
                  <span className="flex items-center gap-2">
                    <span className="font-mono text-xs tabular">#{n + 1}</span>
                    <Badge variant={a.severity === "warning" ? "destructive" : "secondary"}>{a.severity}</Badge>
                    <span className="font-mono text-xs">{fmtTime(a.time).slice(11)}</span>
                    {a.uses_model_frame ? <span className="text-xs text-muted-foreground">model frame</span> : null}
                  </span>
                  <span className="mt-1 block">
                    {a.country ? `${flag(a.country.iso2)} ${a.country.name}` : "Over water"} · <span className="font-mono text-xs">{fmtLatLon(a.latlon)}</span>
                  </span>
                  <span className="block text-xs text-muted-foreground tabular">
                    top {a.min_bt_k} K ({kelvinToCelsius(a.min_bt_k).toFixed(0)} °C) · cooling {a.cooling_k_per_15min} K/15 min · {a.area_km2.toLocaleString()} km²
                  </span>
                </button>
              </li>
            );
          })}
        </ol>
      ) : (
        <p className="px-3 py-3 text-sm text-muted-foreground">No rapidly cooling cells in this {scope === "latest" ? "step" : "window"}.</p>
      )}
    </div>
  ) : (
    <p className="px-3 py-3 text-sm text-muted-foreground">{loading ? "Scanning" : "No data"}</p>
  );

  return (
    <WorkspaceColumns id="nc" left={{ title: "Watch area", content: controls }} right={{ title: "Alerts", content: list }}>
      <Panel
        title={
          <span className="flex items-center gap-2">
            <CloudLightning aria-hidden className="size-4 text-primary" />
            {data ? (
              <>
                <span title="Latest native scan">{`${sensorLabel(data.sensor)} · ${fmtTime(data.latest.t)} · ${fmtIst(data.latest.t)}`}</span>
                <span className="text-xs font-normal text-muted-foreground">{fmtAge(data.latest.t)}</span>
              </>
            ) : (
              "Rapid cloud-top cooling"
            )}
          </span>
        }
        id="nc-map"
        className="lg:flex lg:h-full lg:flex-col"
      >
        {loading ? (
          <div className="space-y-3 p-4">
            <p className="text-sm text-muted-foreground">Densifying the latest scans and scanning for cooling cells…</p>
            <Skeleton className="mx-auto aspect-square w-full max-w-lg" />
          </div>
        ) : state?.error ? (
          <Unavailable>{state.error}</Unavailable>
        ) : data ? (
          <AlertMap data={data} alerts={shown} active={active} selected={selected} onSelect={setSelected} onHover={setHovered} />
        ) : null}
      </Panel>
    </WorkspaceColumns>
  );
}

const BOX_PAD = 6;
const BOX_MIN = 22;

/** Padded cell box, never smaller than BOX_MIN crop pixels so small cells stay visible. */
function boxRect([r0, c0, r1, c1]: [number, number, number, number]) {
  const w = Math.max(c1 - c0 + 2 * BOX_PAD, BOX_MIN);
  const h = Math.max(r1 - r0 + 2 * BOX_PAD, BOX_MIN);
  return { x: (c0 + c1) / 2 - w / 2, y: (r0 + r1) / 2 - h / 2, width: w, height: h };
}

function AlertMap({
  data,
  alerts,
  active,
  selected,
  onSelect,
  onHover,
}: {
  data: Nowcast;
  alerts: Alert[];
  active: number | null;
  selected: number | null;
  onSelect: (n: number | null) => void;
  onHover: (n: number | null) => void;
}) {
  const cfg = useConfig();
  const [probe, setProbe] = useState<ProbePoint | null>(null);
  const [view, setView] = useState<ZoomView>(ZOOM_IDENTITY);
  const codes = useMemo(() => decodeBtArray(data.latest.array), [data.latest.array]);
  const size = data.crop.size;
  const hitAt = (fx: number, fy: number): number | null => {
    const x = fx * size;
    const y = fy * size;
    let best: number | null = null;
    let bestArea = Infinity;
    for (const a of alerts) {
      const r = boxRect(a.bbox);
      const area = r.width * r.height;
      if (x >= r.x && x <= r.x + r.width && y >= r.y && y <= r.y + r.height && area < bestArea) {
        best = data.alerts.indexOf(a);
        bestArea = area;
      }
    }
    return best;
  };
  const under = probe?.via === "pointer" && codes ? hitAt((probe.x + 0.5) / codes.width, (probe.y + 0.5) / codes.height) : null;
  useEffect(() => onHover(under), [under, onHover]);
  if (!codes) return <Unavailable>No pixel data for the latest scan</Unavailable>;
  const k = probe ? kelvinAt(codes, probe.x, probe.y) : NaN;
  const scale = size / codes.width;
  const ll =
    probe && data.geo ? latLon(data.geo.projection, data.crop.row + (probe.y + 0.5) * scale, data.crop.col + (probe.x + 0.5) * scale) : null;
  const country = probe ? countryAt(data.geo?.places, probe.x, probe.y, codes.width, codes.height) : null;
  const left = probe ? (view.ox + ((probe.x + 0.5) / codes.width) * view.s) * 100 : 0;
  const top = probe ? (view.oy + ((probe.y + 0.5) / codes.height) * view.s) * 100 : 0;
  return (
    <figure className="flex flex-col px-4 pt-3 pb-3 lg:min-h-0 lg:flex-1">
      <div className="lg:min-h-0 lg:flex-1 lg:[container-type:size]">
        <div className="mx-auto w-full max-w-[min(66vh,100%)] lg:w-[min(100cqw,100cqh)] lg:max-w-none">
          <ProbeSurface
            width={codes.width}
            height={codes.height}
            probe={probe}
            onProbe={setProbe}
            view={view}
            onView={setView}
            onPick={(fx, fy) => {
              const n = hitAt(fx, fy);
              onSelect(n === selected ? null : n);
            }}
            label={`Latest scan with ${alerts.length} alert cells`}
            className="border-2 border-primary/60"
            overlay={
              probe && probe.via === "pointer" ? (
                <div
                  aria-hidden
                  className="pointer-events-none absolute z-10 rounded-md border bg-popover/95 px-2 py-1 text-xs shadow-md"
                  style={{
                    left: `${left}%`,
                    top: `${top}%`,
                    transform: `translate(${left > 60 ? "calc(-100% - 12px)" : "12px"}, ${top > 70 ? "calc(-100% - 12px)" : "12px"})`,
                  }}
                >
                  {Number.isFinite(k) ? (
                    <span className="block font-semibold tabular">
                      {k.toFixed(1)} K · {kelvinToCelsius(k).toFixed(1)} °C
                    </span>
                  ) : null}
                  {Number.isFinite(k) ? <span className="block text-muted-foreground">{classifyTemperature(cfg, k)}</span> : null}
                  {data.geo ? <span className="block font-mono">{fmtLatLon(ll, 3)}</span> : null}
                  {data.geo?.places ? <span className="block">{country ? `${flag(country.iso2)} ${country.name}` : "Water"}</span> : null}
                  {under != null ? <AlertTip n={under} a={data.alerts[under]} /> : null}
                </div>
              ) : null
            }
          >
            <div className="relative">
              <TirCanvas layer={{ kind: "codes", data: codes }} alt="Latest brightness-temperature scan" />
              {data.geo?.places ? <BordersLayer places={data.geo.places} size={size} /> : null}
              <svg viewBox={`0 0 ${size} ${size}`} preserveAspectRatio="none" className="absolute inset-0 size-full">
                {alerts.map((a) => {
                  const n = data.alerts.indexOf(a);
                  const colour = a.severity === "warning" ? "#e11d48" : "#f59e0b";
                  const on = n === active;
                  const dim = active != null && !on;
                  const rect = boxRect(a.bbox);
                  return (
                    <g key={n} opacity={dim ? 0.25 : a.time === data.window.last ? 1 : 0.7}>
                      {on ? <rect {...rect} fill={colour} fillOpacity={0.18} stroke="white" strokeWidth={5} vectorEffect="non-scaling-stroke" /> : null}
                      <rect {...rect} fill="none" stroke={colour} strokeWidth={on ? 2.5 : 1.6} vectorEffect="non-scaling-stroke" />
                      <text
                        x={rect.x + rect.width + 2}
                        y={rect.y + size / 50}
                        fontSize={size / (on ? 28 : 40)}
                        fontWeight={on ? 700 : 400}
                        fill={colour}
                        stroke="black"
                        strokeWidth={0.4}
                        paintOrder="stroke"
                      >
                        {n + 1}
                      </text>
                    </g>
                  );
                })}
              </svg>
            </div>
          </ProbeSurface>
        </div>
      </div>
      <figcaption className="mt-2 shrink-0 text-center text-xs text-muted-foreground">
        Each box is a cloud top cooling fast enough to signal a growing storm: red warning, amber watch, numbered as in the list.
        Hover or click a box or an alert to match them. The scan shown is the latest {data.latest.kind === "native" ? "observation" : "frame"};
        boxes from earlier steps are fainter.
      </figcaption>
    </figure>
  );
}

function AlertTip({ n, a }: { n: number; a: Alert }) {
  return (
    <span className="mt-1 block border-t pt-1">
      <span className={cn("font-semibold", a.severity === "warning" ? "text-destructive" : "text-amber-600")}>
        #{n + 1} {a.severity}
      </span>{" "}
      <span className="font-mono">{fmtTime(a.time).slice(11)}</span>
      <span className="block text-muted-foreground tabular">
        cooling {a.cooling_k_per_15min} K/15 min · top {kelvinToCelsius(a.min_bt_k).toFixed(0)} °C
      </span>
    </span>
  );
}
