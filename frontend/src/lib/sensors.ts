import { api, type CorpusCoverage } from "@/lib/api";
import { DEFAULT_SENSORS } from "@/lib/format";

export type SensorOption = {
  id: string;
  cadence_min: number | null;
  /** Frames present locally; null when the corpus endpoint could not say. */
  frames_local: number | null;
};

/** Sensors the index knows about, for pickers. Falls back to the params.yaml list, marked
 *  as unverified, when the corpus endpoint is unreachable, so the picker still works. */
export async function listSensors(): Promise<{ sensors: SensorOption[]; note: string | null }> {
  try {
    const cov = await api<CorpusCoverage>("/v1/corpus/coverage");
    if (cov.available && cov.sensors?.length) {
      return {
        sensors: cov.sensors.map((s) => ({
          id: s.sensor,
          cadence_min: s.cadence_min,
          frames_local: s.frames_local,
        })),
        note: null,
      };
    }
    return {
      sensors: DEFAULT_SENSORS.map((id) => ({ id, cadence_min: null, frames_local: null })),
      note: cov.reason ?? "corpus index unavailable",
    };
  } catch (e) {
    return {
      sensors: DEFAULT_SENSORS.map((id) => ({ id, cadence_min: null, frames_local: null })),
      note: e instanceof Error ? e.message : "corpus endpoint unreachable",
    };
  }
}
