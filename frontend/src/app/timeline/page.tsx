// src/app/timeline/page.tsx
import { fetchDriftReport } from "@/lib/api";

export default async function TimelinePage() {
  let report = null;
  try {
    report = await fetchDriftReport("goes19");
  } catch (e) {
    // Fallback when endpoint is offline
  }

  return (
    <div className="p-8 max-w-6xl mx-auto space-y-6">
      <div className="border-b pb-4">
        <h1 className="text-2xl font-bold tracking-tight">Data Drift & Retrain Pipeline</h1>
        <p className="text-sm text-neutral-400 mt-1">
          Telemetry monitoring incoming frame ingestion and Brightness Temperature distribution shift.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <div className="bg-neutral-900 border border-neutral-800 p-6 rounded-xl">
          <p className="text-xs text-neutral-400 font-medium">New Indexed Frames</p>
          <p className="text-3xl font-bold text-neutral-100 mt-2">{report?.new_frames_count ?? "0"}</p>
          <p className="text-[11px] text-neutral-500 mt-1">Ingested via Kaggle datasets</p>
        </div>

        <div className="bg-neutral-900 border border-neutral-800 p-6 rounded-xl">
          <p className="text-xs text-neutral-400 font-medium">Days Since Last Training</p>
          <p className="text-3xl font-bold text-neutral-100 mt-2">{report?.days_since_last_run ?? "0"}</p>
          <p className="text-[11px] text-neutral-500 mt-1">MLflow Run Lineage</p>
        </div>

        <div className={`border p-6 rounded-xl ${report?.trigger_retrain ? "bg-red-950/20 border-red-800" : "bg-neutral-900 border-neutral-800"}`}>
          <p className="text-xs text-neutral-400 font-medium">Retrain Gate Status</p>
          <p className="text-xl font-bold text-neutral-100 mt-2">
            {report?.trigger_retrain ? "Retrain Triggered" : "Baseline Nominal"}
          </p>
          <p className="text-[11px] text-neutral-500 mt-1">
            {report?.trigger_reason ?? "Distribution shift within threshold"}
          </p>
        </div>
      </div>
    </div>
  );
}