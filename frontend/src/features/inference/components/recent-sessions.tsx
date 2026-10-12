"use client";

import { FolderOpen, History, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState, useSyncExternalStore } from "react";

import { useSensorLabel } from "@/components/config-provider";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { api, errorMessage } from "@/lib/api";
import type { InterpolateResult } from "@/lib/api-workspace";
import { fmtNum, fmtTime } from "@/lib/format";

export type RunSummary = {
  id: string;
  at: string;
  source: "index" | "upload";
  sensor: string | null;
  t0: string | null;
  t2: string | null;
  gap_min: number;
  size: number;
  center: [number, number] | null;
  files: string[] | null;
  ssim: number | null;
  blend_ssim: number | null;
  model_version: string | null;
};

let clock = 0;
function subscribeClock(cb: () => void) {
  clock = Date.now();
  const id = window.setInterval(() => {
    clock = Date.now();
    cb();
  }, 30_000);
  cb();
  return () => window.clearInterval(id);
}
const getClock = () => clock;

function ago(iso: string, now: number): string {
  const s = Math.max(0, Math.round((now - Date.parse(iso)) / 1000));
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

export function RecentSessions({
  version,
  onOpen,
  disabled,
}: {
  /** Bumped by the parent after each run so the list refreshes. */
  version: number;
  onOpen: (result: InterpolateResult, summary: RunSummary) => void;
  disabled: boolean;
}) {
  const sensorLabel = useSensorLabel();
  const now = useSyncExternalStore(subscribeClock, getClock, () => 0);
  const [items, setItems] = useState<RunSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [opening, setOpening] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const body = await api<{ items: RunSummary[] }>("/v1/runs?limit=12");
      setItems(body.items);
      setError(null);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load, version]);

  async function open(s: RunSummary) {
    setOpening(s.id);
    try {
      onOpen(await api<InterpolateResult>(`/v1/runs/${s.id}`), s);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setOpening(null);
    }
  }

  async function clear() {
    await api("/v1/runs", { method: "DELETE" }).catch(() => null);
    void load();
  }

  return (
    <section aria-labelledby="inf-recent" className="border-t border-rule">
      <div className="flex items-center justify-between gap-2 px-3 pt-3 pb-1">
        <h3 id="inf-recent" className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
          <History aria-hidden className="size-3.5" /> Your recent runs
        </h3>
        {items?.length ? (
          <Button type="button" variant="ghost" size="xs" onClick={() => void clear()} title="Delete your stored runs">
            <Trash2 aria-hidden /> Clear
          </Button>
        ) : null}
      </div>
      {error ? <p className="px-3 pb-2 text-xs text-error">{error}</p> : null}
      {items === null ? (
        <div className="space-y-2 px-3 pb-3">
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      ) : items.length ? (
        <ul className="divide-y divide-rule pb-1">
          {items.map((s) => {
            const title =
              s.source === "upload"
                ? `Upload · ${(s.files ?? []).slice(0, 2).join(", ")}`
                : `${sensorLabel(s.sensor ?? "")} · ${fmtTime(s.t0)} +${s.gap_min} min`;
            const detail = [
              `${s.size} px`,
              s.ssim != null ? `SSIM ${fmtNum(s.ssim, 3)}${s.blend_ssim != null ? ` (blend ${fmtNum(s.blend_ssim, 3)})` : ""}` : "not scored",
              now ? ago(s.at, now) : null,
            ]
              .filter(Boolean)
              .join(" · ");
            return (
              <li key={s.id} className="flex items-center gap-2 px-3 py-2">
                <div className="min-w-0 flex-1">
                  <p className="truncate text-xs text-ink" title={title}>
                    {title}
                  </p>
                  <p className="truncate text-xs text-ink-muted">{detail}</p>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="xs"
                  disabled={disabled || opening !== null}
                  aria-label={`Open ${title}`}
                  onClick={() => void open(s)}
                >
                  <FolderOpen aria-hidden /> {opening === s.id ? "Opening" : "Open"}
                </Button>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="px-3 pb-3 text-xs text-ink-muted">No runs yet</p>
      )}
    </section>
  );
}
