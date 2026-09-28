"use client";

import { History, RotateCcw, Trash2 } from "lucide-react";
import { useSyncExternalStore } from "react";
import { Button } from "@/components/ui/button";
import { useSensorLabel } from "@/components/config-provider";
import { fmtNum, fmtTime } from "@/lib/format";
import { clearSessions, useSessions, type Session } from "@/features/inference/lib/sessions";

/** A coarse wall clock for "5 min ago": ticks every 30 s while mounted, 0 on the server. */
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

/** Kept in this browser only; upload runs cannot reload since their files were never stored. */
export function RecentSessions({ onReload, disabled }: { onReload: (s: Session) => void; disabled: boolean }) {
  const sensorLabel = useSensorLabel();
  const sessions = useSessions();
  const now = useSyncExternalStore(subscribeClock, getClock, () => 0);

  return (
    <section aria-labelledby="inf-recent" className="border-t border-rule">
      <div className="flex items-center justify-between gap-2 px-3 pt-3 pb-1">
        <h3 id="inf-recent" className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
          <History aria-hidden className="size-3.5" /> Recent sessions
        </h3>
        {sessions.length ? (
          <Button type="button" variant="ghost" size="xs" onClick={clearSessions} title="Clear sessions">
            <Trash2 aria-hidden /> Clear
          </Button>
        ) : null}
      </div>
      {sessions.length ? (
        <ul className="divide-y divide-rule pb-1">
          {sessions.map((s) => {
            const reloadable = s.source === "corpus" && s.sensor && s.t0;
            const title =
              s.source === "corpus"
                ? `${sensorLabel(s.sensor ?? "")} · ${fmtTime(s.t0)} +${s.gap} min`
                : `Upload · ${(s.files ?? []).slice(0, 2).join(", ")}`;
            const detail = [
              `${s.size} px`,
              s.center ? `centre ${s.center.join(", ")}` : "frame centre",
              s.ssim !== null ? `SSIM ${fmtNum(s.ssim, 3)}` : "no truth",
              now ? ago(s.at, now) : null,
            ]
              .filter(Boolean)
              .join(" · ");
            return (
              <li key={s.id} className="px-3 py-2">
                <p className="truncate text-xs text-ink" title={title}>{title}</p>
                <p className="truncate text-xs text-ink-muted">{detail}</p>
                <Button
                  type="button"
                  variant="outline"
                  size="xs"
                  className="mt-1"
                  disabled={!reloadable || disabled}
                  aria-label={`Reload ${title}`}
                  title={
                    !reloadable
                      ? "Files not kept"
                      : disabled
                        ? "Run in progress"
                        : "Reload and rerun"
                  }
                  onClick={() => onReload(s)}
                >
                  <RotateCcw aria-hidden /> {reloadable ? "Reload" : "Files not kept"}
                </Button>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="px-3 pb-3 text-xs text-ink-muted">No sessions</p>
      )}
    </section>
  );
}
