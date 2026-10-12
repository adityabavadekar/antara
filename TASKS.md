If you want like exactly what to do:

*Datasets are on Kaggle* (4 public datasets | 1,327 frames total | ~28 GB)

• *goes19-frames*: 350 frames | 5424×5424 | 10m cadence
https://www.kaggle.com/datasets/pad1tya/antara-goes19-frames

• *himawari9-frames*: 350 frames | 5500×5500 | 10m cadence
https://www.kaggle.com/datasets/pad1tya/antara-himawari9-frames

• *insat3ds-frames*: 319 frames | 2816×2805 | 30m cadence
https://www.kaggle.com/datasets/pad1tya/antara-insat3ds-frames

• *insat3dr-frames*: 308 frames | 2816×2805 | 30m cadence
https://www.kaggle.com/datasets/pad1tya/antara-insat3dr-frames

📌 Dataset Notes
* **Format:** Every file is `.h5` holding raw arrays + onboard granule calibration LUT (reproducible BT per file, no external tables needed).
* **Values:** Brightness Temperature in Kelvin (180–330 K typical span). Values outside 150–350 K are invalid and must be flagged.
* **Metadata:** Use `index.csv` for precomputed stats (`bt_min/max/mean/std`, NaN/cloud fractions, timestamp, shape) before reading any `.h5`.
* **Coverage:** Early-to-mid September 2026 (contiguous). Event/cyclone windows will be ingested separately; pipeline modules must avoid hardcoded window assumptions.

Task
* *Objective:* Given frames at T0 and T2, synthesize the middle frame T1.
* *Domain Shift:* Supervision is derived from 10-min sensors (20-min input gap), while target INSAT frames have a 30-min cadence.
* *Evaluation Rule:* Every metric must be evaluated and logged *per gap duration (20 / 40 / 60 min)*. Aggregate metrics obscure gap degradation.
* *Splits Rule: Split chronologically by entire window boundaries only* (never random, to avoid temporal data leakage).

*1. EDA, Cadence & Triplet Yield*
* Compute exact valid $T_0/T_1/T_2$ triplet counts per sensor (a single missing granule breaks 3 triplets).
* Validate cadence intervals: flag deviations outside $10 \pm 2.5\text{ min}$ or $30 \pm 3.0\text{ min}$.
* Analyze BT distributions, cross-sensor histograms, and cloud fractions over time.
* Use `index.csv` for calculations; open `.h5` files only for pixel-level operations.
* Required deliverables: final usable triplet counts and list of invalid timestamp gaps.
* Multi-Gap Yields: Compute triplet availability across all evaluation gaps: 20m, 30m, 40m, and 60m.
* Artifact & Sensor Anomaly Screening: Filter corrupted scan lines, off-disk NaN anomalies, and INSAT LUT saturation clipping.

*2. MLflow Tracking, Model Registry & Drift*
• *Training Run Tracking:* Log epoch losses, learning rate curves, and step-wise loss breakdown live during training runs.
• *Validation Metrics:* Track SSIM, PSNR, and L1 error (in Kelvin) broken down *per gap duration (20/40/60m)* and per sensor.
• *Key Alignment:* Lock and align metric keys directly between training scripts and MLflow dashboards.
• *Artifact & Model Logging:* Save best model weights (`.pt`), sample qualitative visual triplet comparisons, and run configs automatically.
• *Model Registry:* Register passing checkpoints under `antara-interpolator` and tag the top-scoring model as `Champion` for deployment.
• *Drift Telemetry:* Track live inference BT mean/std and cloud fractions relative to baseline numbers from `index.csv`.
• *Metadata & Lineage:* Log sensor name, gap duration, window ID, total frame count, and git SHA for full reproducibility.
• *Validation:* Build and verify the tracking and logging flow using synthetic/mock runs before connecting the live training loop.

*3. Inference & Model Serving*
* `POST /interpolate`: Takes 2 frames, returns synthetic middle frame (sub-second target on CPU @ 256×256).
* Batch endpoint: densify 24h of INSAT frames and output `.nc`.
* Validate inputs: enforce consecutive frame checks, valid shape, and 150–350 K BT range.
* Response schema: include requested gap duration and model version for lineage tracking.
* Index-based lookup: resolve frames via `index.csv` rather than directory scanning.
• *Core Endpoints:*
  - `POST /interpolate`: Accepts two consecutive frames ($T_0, T_2$), returns the synthesized middle frame $\hat{T}_1$ (sub-second target on CPU for $256\times256$).
  - `POST /batch/densify`: Takes a 24h sequence of 30-min INSAT frames, interpolates to 15-min cadence, and exports a CF-compliant NetCDF (`.nc`) file.
  - `GET /preview/animation`: Generates an interactive 3-frame or multi-frame sequence preview (GIF / PNG stream) for the frontend.
• Preprocessing & Postprocessing Pipeline

*4. CI/CD & Build Validation*
* Baseline status: CI is passing (Ruff, `ty`, TypeScript, 50 unit tests).
* Enforcement: lint + typecheck + unit tests required on all PRs.
* Model gate: automated failure if a proposed checkpoint regresses on SSIM benchmark.
* Pipeline validation: verify full execution and containerized predictions via `docker compose up`.
* Repository boundary: data corpus must remain external; keep only minimal fixtures (<5 MB) under `tests/fixtures/`.

*5. Modeling & Frontend*
* Model training and event-window extraction are in progress.
* Frontend foundation (Next.js, Tailwind, shadcn, dark mode, API routing) is integrated.

*MLOps Lifecycle*

The MLOps lifecycle runs in a continuous loop: Airflow orchestrates raw satellite data ingest into versioned Kaggle Datasets (.h5 + index.csv), training pipelines log hyperparameters, code Git SHAs, and per-gap metrics (SSIM, PSNR, L₁ Kelvin across 20/30/40/60 min) to MLflow, automated CI/CD quality gates promote only models outperforming the current SSIM benchmark to the MLflow Model Registry as Champion, Dockerized FastAPI serves the champion model for real-time /interpolate and 24h batch NetCDF densification, and live inference telemetry tracks BT distributions and cloud fractions against dataset baselines to detect data drift and trigger retraining.

*Open Issues (after merging `ci-cd` + `serving-inference`, 2026-09-28)*

*`serving-inference` (merged, needs follow-up):*
* CI will fail on `main` until fixed: `ruff check` reports 2 errors, `ruff format --check` flags 2 files, and `ty` flags `src/antara/serving/app.py:158` (`delta_minutes.is_integer()` on an `int | float`).
* Security: `/batch/densify` accepts `index_path` and `output_path`, and `/preview/animation` accepts `index_path`, straight from the request, so a caller can read or write any server path. Restrict them to the configured data/outputs roots.

*`ci-cd` (merged, one item left):*
* Model gate missing: CI should fail when a proposed checkpoint regresses on the SSIM benchmark.

*`feature/mlflow-tracking` (not merged, needs changes and a working run):*
* Train/evaluate log hardcoded placeholder metrics (`val_loss 0.042`, `test_rmse 1.05`) and a fake `model/MLmodel` artifact; no real per-gap (20/40/60m), per-sensor SSIM/PSNR/L1 metrics.
* Registry name is `antara-model`; should be `antara-interpolator` with a `Champion` alias. No drift telemetry or lineage (git SHA, window ID, frame count).
* `INFERENCE_LATENCY` histogram is defined but never observed.
* Frontend calls `/api/v1/inference/interpolate` and `/api/v1/monitoring/drift/*`, which don't exist on the backend; the `api.ts` rewrite drops `ApiError`/`api<T>()`.
* `docker-compose.yml` conflicts with the one merged from `ci-cd`; Prometheus/Grafana services need adding to it.
