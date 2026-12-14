"use client";
import { useEffect, useState } from "react";
import { CompareViewport, type ViewMode } from "@/components/thermal/compare-viewport";
import type { ColormapName } from "@/components/thermal/colormap";
import { Panel } from "@/components/layout/panel";
import { WorkspaceColumns } from "@/features/inference/components/workspace-columns";
import { MetricsTable } from "@/features/inference/components/metrics-table";
import { useSensorLabel } from "@/components/config-provider";
import type { InterpolateResult } from "@/lib/api-workspace";
import { fmtTime } from "@/lib/format";
import scenes from "@/recorded/scenes.json";

export function Replay({ initial }: { initial: ViewMode }) {
  const [scene, select] = useState(0);
  const [loaded, setLoaded] = useState<{ index: number; data: InterpolateResult | null }>();
  const [mode, setMode] = useState<ViewMode>(initial);
  const [color, setColor] = useState<ColormapName>("thermal");
  const label = useSensorLabel();
  useEffect(() => {
    const ctl = new AbortController();
    fetch("/recordings/" + (scene + 1) + ".json", { signal: ctl.signal })
      .then((res) => {
        if (!res.ok) throw Error();
        return res.json();
      })
      .then((data) => setLoaded({ index: scene, data }))
      .catch(() => {
        if (!ctl.signal.aborted) setLoaded({ index: scene, data: null });
      });
    return () => ctl.abort();
  }, [scene]);
  const result = loaded?.index === scene ? loaded.data : undefined;
  const selected = scenes[scene];
  return (
    <div className="p-3 sm:p-4 lg:h-[calc(100svh-3.5rem)] lg:overflow-hidden">
      <WorkspaceColumns
        id="recorded"
        left={{
          title: "Recorded scenes",
          content: (
            <div className="flex gap-2 p-3 overflow-x-auto lg:flex-col">
              {scenes.map((s, index) => (
                <button
                  type="button"
                  key={index}
                  aria-pressed={index === scene}
                  onClick={() => select(index)}
                  className="shrink-0 rounded-lg border p-3 text-left text-sm hover:bg-muted aria-pressed:border-primary aria-pressed:bg-muted"
                >
                  <strong>
                    {label(s.sensor)} · {s.gap_min} min
                  </strong>
                  <span className="block">{fmtTime(s.t0)}</span>
                  <span className="block text-xs text-muted-foreground">
                    {s.crop.size} px · ({s.crop.row}, {s.crop.col})
                  </span>
                </button>
              ))}
            </div>
          ),
        }}
        right={{
          title: "Measurements",
          content: result ? (
            <>
              <p className="p-3 text-sm">Against the observation at {fmtTime(result.t1)}</p>
              <MetricsTable model={result.metrics.model} blend={result.metrics.blend} />
              <div className="space-y-2 border-t p-4 text-sm">
                <p>{result.model_version}</p>
                <p>Recorded latency · {result.latency_ms} ms</p>
                <p className="text-muted-foreground">Predictions and observations from a saved EC2 run.</p>
                {result.sensor === "insat3ds" ? (
                  <p>Data Source MOSDAC/SAC/ISRO. <a className="underline" href="https://mosdac.gov.in">https://mosdac.gov.in</a></p>
                ) : result.sensor === "goes19" ? (
                  <a className="underline" href="https://registry.opendata.aws/noaa-goes/">GOES-19 imagery from NOAA</a>
                ) : null}
              </div>
            </>
          ) : null,
        }}
      >
        <Panel
          title={label(selected.sensor) + " · " + selected.gap_min + " min gap"}
          id="recorded-viewer"
          className="lg:flex lg:h-full lg:flex-col"
          actions={
            <span className="text-xs">
              {fmtTime(selected.t0)} → {fmtTime(selected.t2)}
            </span>
          }
        >
          {result ? (
            <CompareViewport
              key={scene}
              result={result}
              busy={false}
              mode={mode}
              onModeChange={setMode}
              colormap={color}
              onColormapChange={setColor}
            />
          ) : (
            <p role="status" className="p-4">
              {result === null ? "Could not load this recording. Please reload." : "Loading recorded frames…"}
            </p>
          )}
        </Panel>
      </WorkspaceColumns>
    </div>
  );
}
