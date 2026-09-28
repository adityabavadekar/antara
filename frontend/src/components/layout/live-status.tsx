"use client";

import { RefreshCw } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { API_BASE, type Health, type MonitoringStatus } from "@/lib/api";
import { useSensorLabel } from "@/components/config-provider";

import { usePoll } from "@/lib/use-poll";
import { cn } from "@/lib/utils";

const POLL_MS = 15_000;

/** The spoken summary is a separate live region that changes only when the state does. */
export function LiveStatus() {
  const sensorLabel = useSensorLabel();
  const health = usePoll<Health>("/health", POLL_MS);
  const mon = usePoll<MonitoringStatus>("/v1/monitoring/status", POLL_MS);

  const h = health.result;
  const apiState: "pending" | "up" | "degraded" | "down" = !h
    ? "pending"
    : h.state === "ok"
      ? h.data.status === "ok"
        ? "up"
        : "degraded"
      : "down";
  const apiText = { pending: "Checking API", up: "API up", degraded: "API degraded", down: "API down" }[apiState];
  const served =
    h?.state === "ok" ? (h.data.model_loaded ? (h.data.model_version ?? h.data.model_alias) : "No model") : null;

  const m = mon.result?.state === "ok" ? mon.result.data : null;
  const drifted = (m?.sensors ?? []).filter((s) => s.drifted).map((s) => sensorLabel(s.sensor));
  const retrain = m?.retrain?.trigger ?? false;

  const updated = health.updatedAt ? new Date(health.updatedAt).toISOString().slice(11, 19) + "Z" : null;
  const spoken = [apiText, served ? `serving ${served}` : null, drifted.length ? `drift on ${drifted.join(", ")}` : null]
    .filter(Boolean)
    .join(". ");

  return (
    <div className="flex min-w-0 items-center gap-2 text-sm">
      <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
        <span
          aria-hidden
          className={cn(
            "size-2 rounded-full",
            apiState === "up" && "bg-success",
            apiState === "degraded" && "bg-warn",
            apiState === "down" && "bg-error",
            apiState === "pending" && "bg-muted-foreground motion-safe:animate-pulse",
          )}
        />
        <span className={cn(apiState === "down" ? "text-error" : "text-foreground")}>{apiText}</span>
      </span>
      {served ? (
        <Badge variant="secondary" className="hidden font-mono sm:inline-flex" title="Served model version">
          {served}
        </Badge>
      ) : null}
      {drifted.length ? (
        <Badge variant="destructive" className="hidden md:inline-flex">
          Drift: {drifted.join(", ")}
        </Badge>
      ) : null}
      {retrain ? (
        <Badge variant="outline" className="hidden border-warn/50 text-warn md:inline-flex">
          Retrain due
        </Badge>
      ) : null}
      <Tooltip>
        <TooltipTrigger asChild>
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Refresh status"
            onClick={() => {
              health.refresh();
              mon.refresh();
            }}
          >
            <RefreshCw aria-hidden className={cn(health.loading && "motion-safe:animate-spin")} />
          </Button>
        </TooltipTrigger>
        <TooltipContent>
          {health.paused ? "Paused while tab hidden" : updated ? `Updated ${updated}, every 15 s` : "Checking"} ·{" "}
          {API_BASE}
        </TooltipContent>
      </Tooltip>
      <span role="status" aria-live="polite" className="sr-only">
        {h ? spoken : ""}
      </span>
    </div>
  );
}
