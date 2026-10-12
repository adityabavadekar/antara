"use client";

import type { AppConfig } from "@/lib/api";

export type PageHelp = { lead: string; how: { term: string; text: React.ReactNode }[] };

export function pageHelp(href: string, cfg: AppConfig | null): PageHelp | null {
  switch (href) {
    case "/":
      return {
        lead: "Antara generates the thermal-infrared frame between two geostationary scans, so a 30-minute INSAT-3DS series can be read at 15 minutes. A generated frame is an estimate, not an observation; every score is measured on held-out scans and compared with the simple average of the two inputs.",
        how: [
          { term: "Input", text: "Two calibrated brightness-temperature frames (kelvin) from one sensor, T0 and T2." },
          { term: "Output", text: "T̂1, the frame at the midpoint T0 + (T2 − T0) / 2." },
          { term: "Baseline", text: "The linear blend (T0 + T2) / 2. It cannot move clouds, so it smears them." },
          { term: "Validation", text: "Scans are split by time into train, validation and test windows. A gap is scored only where a real scan exists at its midpoint." },
        ],
      };
    case "/corpus":
      return {
        lead: "Full-disk thermal-infrared scans, calibrated to brightness temperature and indexed one row per scan. The index decides what can be trained and tested: a missing scan breaks every triplet that needs it.",
        how: [
          {
            term: "Sources",
            text: (
              <ul className="space-y-1">
                {(cfg?.sensors ?? []).map((s) => (
                  <li key={s.id}>
                    <span className="text-foreground">{s.label}</span>
                    {s.band ? ` (${s.band}, every ${s.cadence_min} min)` : ""}: {s.attribution ?? "source not recorded"}
                  </li>
                ))}
              </ul>
            ),
          },
          { term: "Calibration", text: "Raw counts become brightness temperature with each granule's own coefficients (Planck inversion for GOES and Himawari, the onboard lookup table for INSAT), stored with the file so every value is reproducible." },
          { term: "Validation", text: "Values outside 150–350 K are invalid. Scan times are checked against each sensor's cadence; gaps are listed per sensor." },
          { term: "Space pixels", text: "INSAT marks space as 180 K rather than as missing. It is removed before mean temperature and cloud fraction are computed." },
          { term: "Triplets", text: "A triplet is (T0, T1, T2) with T1 exactly midway; each gap needs a real scan at its midpoint." },
        ],
      };
    case "/inference":
      return {
        lead: "Pick two scans of one sensor. The model generates the scan halfway between them; if a real scan exists at that time it is shown beside the prediction and both are scored. Hover a frame for temperature and coordinates; Data lineage lists the exact files used.",
        how: [
          { term: "Pair", text: "T0 and T2 are real scans, the chosen gap apart. Pairs marked “truth” also have a real scan at the midpoint." },
          { term: "Crop", text: "All frames are cut at the same window. A blank centre uses the sensor's default region; click a frame to re-centre." },
          { term: "Scores", text: "Model and linear blend against the real midpoint, on this crop only. One crop is an example, not the test result." },
          { term: "Uploads", text: "NetCDF, HDF5 or NumPy files of brightness temperature. Coordinates are shown only for full-disk frames of a known sensor." },
          { term: "Keys", text: "1–5 switch frames in Focus view; wheel zooms, drag pans, 0 resets." },
        ],
      };
    case "/nowcast":
      return {
        lead: "Growing storms show up in thermal infrared as cloud tops that cool quickly. This page densifies the latest INSAT scans to 15 minutes and flags every cell whose tops cooled faster than motion alone explains, with its place, coldest temperature and cooling rate. An Airflow job runs the same check every 30 minutes and writes GeoJSON.",
        how: [
          { term: "Cooling rate", text: "Each pixel is compared with the coldest pixel a cloud moving at up to 30 m/s could have come from in the previous frame, so drifting clouds do not count as cooling." },
          { term: "Watch and warning", text: "A watch is a cell cooling at least 6 K per 15 minutes while already below 250 K. It becomes a warning when its top is colder than 221 K (deep convection) or it cools 10 K or more per 15 minutes. Thresholds are in params.yaml." },
          { term: "Model frames", text: "Half of the steps use a generated frame, which is what makes 15-minute rates possible from a 30-minute sensor. Those alerts are marked; treat them as earlier but less certain." },
          { term: "Location", text: "Centres come from nominal navigation (a few km). Countries use India's official boundaries." },
          { term: "Automation", text: "The nowcast_alerts DAG runs `antara nowcast` for Central India, the Bay of Bengal, the Arabian Sea and Northeast India at :05 and :35 past each hour." },
        ],
      };
    case "/timeline":
      return {
        lead: "Consecutive real scans with a model frame inserted at each midpoint, doubling the cadence. Real scans have a solid border, model frames a dashed one; the right panel names the file behind each frame or the pair it was made from.",
        how: [
          { term: "Densification", text: "Each pair of neighbouring scans one cadence apart gets one model frame at its midpoint. Pairs with a missing scan between them are skipped and listed." },
          { term: "No truth here", text: "For a 30-minute sensor there is no real scan at the 15-minute midpoint, so these frames cannot be scored. Accuracy is measured on the 10-minute sensors (Evaluation)." },
          { term: "Scrubber", text: "Tall ticks are real scans, short ticks model frames. Click or drag to seek; ← → step, Space plays, Home and End jump." },
          { term: "Export", text: "This frame as PNG or CSV, or the whole sequence as GIF or NetCDF with exact brightness temperature and a flag on generated frames." },
        ],
      };
    case "/evaluation":
      return {
        lead: "Every training run is scored on the same held-out test scans, per sensor and per gap, next to the linear blend on identical crops. Aggregates hide where the model fails, so the per-gap matrix is the primary result.",
        how: [
          { term: "Split", text: "Each sensor's scans are ordered in time and cut into train, validation and test windows. A triplet belongs to a window only if all three scans fall inside it." },
          { term: "Scored crops", text: "Fixed crops from the central disk, the same for model and blend. Crops with at least 10% of pixels below 240 K are also scored separately as convective." },
          { term: "SSIM", text: "Structural similarity on brightness temperature normalised over the display range; 1 means identical structure." },
          { term: "MAE, RMSE", text: "Mean absolute and root-mean-square error in kelvin." },
          { term: "Dice (cloud)", text: "Overlap of cold-cloud masks (BT below 240 K) between prediction and truth." },
          { term: "Which gaps", text: "A gap is scored only if a real scan exists at its midpoint: 20, 40 and 60 minutes at a 10-minute cadence, only 60 at 30 minutes." },
        ],
      };
    case "/model":
      return {
        lead: "The registered version the API serves: its card, test scores, training lineage and history, and which scene conditions lower its accuracy.",
        how: [
          { term: "Registry", text: "Every training run logs to MLflow. A run worth keeping is registered as challenger; it becomes champion, and is served, only after review." },
          { term: "Promotion gate", text: "A challenger must beat the champion on mean test SSIM and must not be worse on any sensor. CI runs the same check." },
          { term: "Explainability", text: "A surrogate model predicts each test crop's SSIM from scene statistics; SHAP ranks the statistics, LIME explains the worst crops." },
        ],
      };
    default:
      return null;
  }
}
