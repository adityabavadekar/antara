# Antara: system, MLOps and lifecycle

Antara turns INSAT-3DS thermal-infrared scans (every 30 min) into a 15-minute series by
synthesizing the missing middle frame, and uses that series for storm nowcasting over India.

| | |
|---|---|
| Web app | https://antara-umber.vercel.app |
| API | https://api-antara.adixb.me (`/docs` for the OpenAPI reference) |
| MLflow | https://mlflow-antara.adixb.me |
| Grafana | https://grafana-antara.adixb.me |
| Diagrams | [`architecture.html`](architecture.html) · [`insat-ground-truth.html`](insat-ground-truth.html) |

![Antara architecture](architecture.png)

## Contents

1. [Stack: what, where, why](#stack-what-where-why)
2. [Data and EDA](#data-and-eda)
3. [Triplets, splits and INSAT ground truth](#triplets-splits-and-insat-ground-truth)
4. [Models](#models)
5. [Training](#training)
6. [Evaluation and promotion](#evaluation-and-promotion)
7. [Key runs and comparison](#key-runs-and-comparison)
8. [MLflow](#mlflow)
9. [CI/CD](#cicd)
10. [Serving API](#serving-api)
11. [Web app](#web-app)
12. [Monitoring: Prometheus and Grafana](#monitoring-prometheus-and-grafana)
13. [Drift](#drift)
14. [Airflow lifecycle](#airflow-lifecycle)
15. [Outputs and assets](#outputs-and-assets)
16. [Setup](#setup)

## Stack: what, where, why

| Tool | Where it runs | Why |
|---|---|---|
| **Kaggle Datasets** | Kaggle | Versioned storage for the frames, one dataset per sensor |
| **DVC** | repo (`dvc.yaml`, `dvc.lock`) | Pipeline stages and input hashes, so a result traces to its data, code and params. Frames are versioned on Kaggle, not in a DVC remote |
| **Kaggle GPU (T4)** | Kaggle notebooks and kernels | Free GPU for training |
| **PyTorch** | training and serving | The three interpolators |
| **MLflow** | EC2, Docker, Postgres backend | Tracking, datasets, artifacts, model registry with `@champion` / `@challenger` |
| **Airflow 3** | local machine | Orchestration: ingest → preprocess → retrain → evaluate, nowcast, reports |
| **GitHub Actions** | GitHub | Lint, types, tests, Docker smoke test, model gate |
| **FastAPI** | EC2, Docker | Serves `@champion`; follows the alias, no rebuild |
| **Redis** | EC2, Docker | Response cache (falls back to an in-process cache) |
| **NGINX + TLS** | EC2 host | Only public entry; services bind to localhost |
| **Prometheus** | EC2, Docker | Metrics and alert rules |
| **Grafana** | EC2, Docker | Dashboards provisioned from the repo |
| **Next.js on Vercel** | Vercel | Web app |
| **Docker Compose** | EC2 | The serving stack; `deploy/deploy.sh` deploys it |

## Data and EDA

| Sensor | Channel | Cadence | Grid | Source | Role |
|---|---|---|---|---|---|
| GOES-19 | ABI C13, 10.35 µm | 10 min | 2 km | NOAA, AWS Open Data | Supervision |
| Himawari-9 | AHI B13, 10.4 µm | 10 min | 2 km | JMA via NOAA, AWS Open Data | Supervision |
| INSAT-3DS | TIR1, 10.8 µm | 30 min | 4 km | ISRO MOSDAC | Target |
| INSAT-3DR | TIR1, 10.8 µm | 30 min, offset 15 min | 4 km | ISRO MOSDAC | 15-minute ground truth only |

- **Ingest** (`antara sync`, `src/antara/data/`): download each granule, convert to brightness
  temperature in kelvin, store the TIR band as float16 HDF5, append a row to
  `data/frames/<sensor>/index.csv` (time, file, BT statistics, cloud fraction, bytes).
  Resumable; storage and free-space limits in `params.yaml → ingest`.
- **Publish** (`antara publish`): one Kaggle dataset per sensor with a dataset card.
- **Corpus:** 1,327 scans, 2–10 Sep 2026 (GOES-19 350, Himawari-9 350, INSAT-3DS 319,
  INSAT-3DR 308).
- **Validate** (`antara validate`): data contracts per sensor; fails on BT outside 150–350 K,
  reports cadence gaps.
- **EDA** (`antara eda`, `src/antara/data/eda.py`): coverage, gaps, triplet yield, cloud cover and
  balance per sensor; writes `outputs/eda/corpus_analysis.txt` and plots. Logged once to MLflow as
  `eda-dataset-profile`.

## Triplets, splits and INSAT ground truth

**Triplet:** three real scans of one satellite, T0, T1, T2. The model sees T0 and T2 and is scored on
the real T1. Defined in `TripletIndex`, `src/antara/training/data.py:128`.

| Sensor | Gaps | Truth at |
|---|---|---|
| GOES-19, Himawari-9 | 20, 40, 60 min | +10, +20, +30 min |
| INSAT-3DS | 60 min only (30-min cadence) | +30 min |

A gap is used only when its half is a whole number of scan intervals; a triplet exists only if all
three scans exist, so a missing scan never widens a gap silently.

**Split** (same class): per sensor, scans sorted by time and cut at 70% and 80%
(`params.yaml → split.ratios`), giving train, validation and test windows. A triplet belongs to a
split only if all three scans lie inside its window, so nothing straddles the boundary. Each
window is logged to MLflow (`goes19.train_window`, …).

**Training samples:** each step picks a random (sensor, gap) pair, a random triplet and a random
256 px crop, with flips and time reversal (`TrainCropDataset`, line 227), seeded by
(seed, epoch, worker). **Evaluation** uses fixed crops (`fixed_eval_set`, line 274), so every
model is scored on identical crops.

**INSAT 15-minute ground truth** (`src/antara/evaluation/cross_sensor.py`, `antara cross-validate`):

```mermaid
flowchart LR
    a["3DS 10:00"] --> m["model frame 10:15"]
    b["3DS 10:30"] --> m
    r["3DR 10:15<br/>reprojected to the 3DS grid<br/>minus the 1.91 K offset"] --> s["score"]
    m --> s
```

- `triples()` pairs each 3DS scan with the next one 30 min later and looks for a 3DR scan within
  ±1 min of the midpoint.
- `reproject()` maps each 3DS crop pixel to lat/lon and samples 3DR there (bilinear).
- The 3DR − 3DS offset is the median over training-period pairs only (−1.91 K), then removed.
- 3DR is never trained on: the two satellites are 8° apart (parallax) and calibrated separately.

## Models

All three take the two scans plus the **time position** (`time_step`, 0.5 for the midpoint) and the
**gap length** in minutes, so one model serves 20-, 30-, 40- and 60-minute gaps and can produce any
time in between. Code: `src/antara/training/model.py`.

| Architecture | Class | How it works |
|---|---|---|
| `gap_unet` | `GapUNet` (line 21) | U-Net on T0, T2, time and gap; predicts a bounded correction (×0.25) on top of the time-weighted blend, so it starts from the blend and learns where the blend smears moving clouds |
| `a1_pyramid` | `FlowGapNet` (line 91) | Coarse-to-fine optical flow in both directions, warps both scans to the target time, blends with an occlusion mask, refines |
| `rife` | `RIFENet` (line 250) | RIFE v4.26 (MIT, hzwer): multi-scale flow and fusion; the one IR channel is repeated to the three it expects; starts from the published video weights |

Choose with `train.arch` in `params.yaml` or `antara train --arch`.

## Training

- **Loss:** L1 + 0.2 × SSIM + 0.1 × gradient on normalized BT (180–330 K).
- **Optimizer:** AdamW, one-cycle schedule, mixed precision, gradient clipping, early stop after 8
  epochs without validation SSIM gain; the best epoch is kept.
- **Code:** `src/antara/training/loop.py` (`fit`), `losses.py`, `config.py`, `data.py`.
- **Where:** Kaggle T4 GPU for real runs (`notebooks/train_kaggle.ipynb`,
  `scripts/kernel/antara_run.py`); the Airflow `retrain` DAG for the automated path.
- **Command:** `antara train --arch rife --weights rife_flownet.pkl --epochs 20 --steps 300`.

### Kaggle notebook

`notebooks/train_kaggle.ipynb`: attach **antara-source** and the `antara-<sensor>-frames` datasets,
turn on GPU and internet, add `MLFLOW_TRACKING_URI`, `MLFLOW_TRACKING_USERNAME` and
`MLFLOW_TRACKING_PASSWORD` as Kaggle secrets, set the run name, architecture and epochs in the
first cell, and run all. The run appears in MLflow. `REGISTER_CHALLENGER = True` also registers it.

## Evaluation and promotion

| Metric | Better | Meaning |
|---|---|---|
| SSIM | higher | Structural similarity to the real scan; the promotion metric |
| MAE (`l1_k`) | lower | Mean absolute BT error, K |
| RMSE | lower | Punishes large errors, K |
| PSNR | higher | Signal-to-noise, dB |
| Dice @ 240 K | higher | Overlap of cold-cloud areas |
| Convective SSIM / MAE | | The same on crops with deep cloud only |
| Gain over blend | higher | Improvement over (T0 + T2) / 2 |

Every metric is logged per sensor and gap and as a mean.

| Version | Run | Model | Test SSIM | MAE |
|---|---|---|---|---|
| v1 `@champion` | `e1-all-sensors` | GapUNet | 0.883 | 1.94 K |
| v2 | `e6-crop384` | GapUNet, 384 px crops | 0.884 | 1.92 K |
| v3 | `e8-gapunet-long` | GapUNet, 30 × 300 steps | 0.910 | 1.67 K |
| v4 `@challenger` | `e11-rife-finetune` | RIFE v4.26 fine-tuned | 0.917 | 1.58 K |

Blend baseline 0.812 / 2.53 K. On 48 real 15-minute INSAT pairs (3DR truth): v4 3.28 K, blend
3.40 K, repeat-last-scan 3.98 K.

**Promotion:** `antara compare --gate` scores challenger and champion on identical test crops and
fails unless the challenger's mean SSIM is higher and no sensor-gap case gets worse. A human then
moves `@champion` in MLflow; the API loads the new alias without a rebuild. Rollback is one alias
move.

**Explainability** (`antara explain`, `src/antara/explain.py`): a surrogate model of per-crop SSIM
over scene features, explained with SHAP and LIME. It shows the model is weakest with fast cloud
motion, large temperature change and long gaps.

## Key runs and comparison

All scored on the same test split of all three sensors (70/10/20, 445 test triplets). Links open the run in MLflow.

| Model | Run | SSIM ↑ | MAE (K) ↓ | Storm crops SSIM ↑ |
|---|---|---|---|---|
| Linear blend (T0 + T2) / 2 | [baseline-linear-blend](https://mlflow-antara.adixb.me/#/experiments/1/runs/0410d6ed61214125a19bc7469124d9f4) | 0.812 | 2.53 | 0.722 |
| GapUNet, trained on INSAT only | [e2-insat-only](https://mlflow-antara.adixb.me/#/experiments/1/runs/f17483da71104e3080bb36b2b563a322) | 0.865 | 2.18 | |
| GapUNet, L1 loss only | [e4-l1-only](https://mlflow-antara.adixb.me/#/experiments/1/runs/abfbdc0db85648c38a8f48320a90beff) | 0.874 | 1.98 | |
| **v1** GapUNet, all sensors (champion) | [e1-all-sensors](https://mlflow-antara.adixb.me/#/experiments/1/runs/aa94e2cb33b44f69bd770531d0b67b20) · [eval](https://mlflow-antara.adixb.me/#/experiments/1/runs/4f8eeb7cb79e48ff8404ef8469aa57b4) | 0.883 | 1.94 | 0.818 |
| GapUNet, width 48 | [e5-width48](https://mlflow-antara.adixb.me/#/experiments/1/runs/5907d8d1e129405e89f0bc698c0012f2) | 0.883 | 1.93 | 0.818 |
| **v2** GapUNet, 384 px crops | [e6-crop384](https://mlflow-antara.adixb.me/#/experiments/1/runs/e975e7db520e43f0a3740aa8b21b33ea) | 0.884 | 1.92 | |
| GapUNet, trained on GOES + Himawari only | [e3-transfer-to-insat](https://mlflow-antara.adixb.me/#/experiments/1/runs/d7aac8f80e2145ad8a56d7efcd3bef18) | 0.884 | 1.93 | |
| RIFE pretrained, no training | [eval-rife-zero-shot-test](https://mlflow-antara.adixb.me/#/experiments/1/runs/99f8170cae8248079374f05555500c29) | 0.887 | 1.89 | 0.823 |
| FlowGapNet at lr 2e-3 (diverged) | [e9-flow-crop384](https://mlflow-antara.adixb.me/#/experiments/1/runs/ab4144d699f14f4491705501d72e67c4) | 0.840 | 2.38 | 0.776 |
| FlowGapNet, fixed (lr 5e-4) | [e7b-flow-pyramid](https://mlflow-antara.adixb.me/#/experiments/1/runs/904b32f211b74c9981ad0a6a935a1dde) | 0.899 | 1.77 | 0.840 |
| **v3** GapUNet, 30 × 300 steps | [e8-gapunet-long](https://mlflow-antara.adixb.me/#/experiments/1/runs/910a47d8edb6429ead46c6aa5901839a) · [eval](https://mlflow-antara.adixb.me/#/experiments/1/runs/d1236ad0286b4527841e2ca23ab25a6d) | 0.910 | 1.67 | 0.855 |
| **v4** RIFE fine-tuned (challenger) | [e11-rife-finetune](https://mlflow-antara.adixb.me/#/experiments/1/runs/91c3e2e035c945b38c2b867cc621bdda) | **0.917** | **1.58** | **0.867** |

**Real 15-minute INSAT (48 test pairs, INSAT-3DR as truth):**

| Model | Run | MAE (K) ↓ |
|---|---|---|
| Repeat last scan | (in every run below) | 3.98 |
| Linear blend | (in every run below) | 3.40 |
| RIFE pretrained | [eval-rife-zero-shot-insat15-vs-insat3dr](https://mlflow-antara.adixb.me/#/experiments/1/runs/4105ae4bbbfa4b99a2ddd3fd1343495f) | 3.37 |
| v3 | [eval-v3-challenger-insat15-vs-insat3dr](https://mlflow-antara.adixb.me/#/experiments/1/runs/709128c00dac4b189eea6cb4146845f0) | 3.32 |
| v1 | [eval-v1-champion-insat15-vs-insat3dr](https://mlflow-antara.adixb.me/#/experiments/1/runs/553adcf0a76d4a709a6e59fe7af2a2ab) | 3.30 |
| FlowGapNet | [eval-e7b-flow-pyramid-insat15-vs-insat3dr](https://mlflow-antara.adixb.me/#/experiments/1/runs/b7b16e48c4ec4d8596496633dcf842a4) | 3.30 |
| **v4** | [eval-e11-rife-finetune-insat15-vs-insat3dr](https://mlflow-antara.adixb.me/#/experiments/1/runs/3e167f39012e40aca3802ded4bab54a2) | **3.28** |

Explainability: [xai-champion-v1-test](https://mlflow-antara.adixb.me/#/experiments/1/runs/30aac05226054a1982f6e753e7b13f13),
[xai-challenger-v2-test](https://mlflow-antara.adixb.me/#/experiments/1/runs/2181b85df73a45f5ab512282933be374). Dataset profile:
[eda-dataset-profile](https://mlflow-antara.adixb.me/#/experiments/1/runs/ab144a49b2d44cea8c8c420f6a18eeec).

**Runs to present:**

1. **`baseline-linear-blend`**: the bar to beat.
2. **`e1-all-sensors` (v1) against `e2` and `e3`**: on INSAT-3DS (60-min gap) the model trained on
   all sensors scores 0.874, trained on INSAT alone 0.872, and trained on GOES + Himawari only,
   never seeing INSAT, 0.874. The 10-minute satellites teach motion that transfers to INSAT.
3. **`e9` → `e7b`**: the flow model diverged at lr 2e-3 and trained cleanly at 5e-4, a tracked
   failure and its fix.
4. **`eval-rife-zero-shot-test`**: a video model with no training already matches v1.
5. **`e11-rife-finetune` (v4)**: best on every metric and every sensor-gap case; passes the gate.
6. **`eval-e11-…-insat15-vs-insat3dr`**: the real 15-minute INSAT check.

Failed runs in the experiment are attempts that crashed or were replayed from Kaggle and
superseded by a finished run of the same name; they are kept, not deleted.

## MLflow

https://mlflow-antara.adixb.me (Docker on EC2, Postgres backend, artifacts on a volume backed up
nightly by `deploy/backup.sh`).

| Experiment | Holds |
|---|---|
| `antara` (id 1) | All real runs |
| `antara-demo` (id 2) | Airflow demo runs |

**Run types** (tag `group`):

| Name | Made by | Contents |
|---|---|---|
| `e1-…`, `e8-gapunet-long`, `e11-rife-finetune` | `antara train` | Params, 9 dataset inputs (sensor × split), time windows, triplet counts, per-epoch curves, test metrics per sensor and gap, progress and report images, checkpoint |
| `eval-<model>-test` | `antara evaluate` | Every metric × sensor × gap on the fixed test crops |
| `eval-<model>-insat15-vs-insat3dr` | `antara cross-validate` | 15-minute INSAT scores, offset, `pairs.json`, hardest pair |
| `xai-<model>-test` | `antara explain` | SHAP importance, LIME cases, plots |
| `baseline-linear-blend`, `eda-dataset-profile` | `antara train`, `antara eda` | Blend reference, dataset profile |

**Registry:** model `antara-interpolator`; each version carries `source_run`, `test_ssim_mean` and
`trigger_reason`. The demo uses `antara-interpolator-demo`.

## CI/CD

`.github/workflows/ci.yaml`, on every push and pull request (docs-only changes skipped).

```mermaid
flowchart LR
    push["push / PR"] --> check["check<br/>Ubuntu + Windows"]
    check --> docker["Docker build<br/>and smoke test"]
    check --> gate["model gate<br/>compare --gate"]
```

| Job | Steps |
|---|---|
| `check` (Ubuntu and Windows) | `task setup` (uv, pnpm) → `task setup-orchestrate` (Linux) → `task check`: ruff, ruff format, `ty`, `tsc`, pytest |
| `docker` | Build the API image, start it, wait for `/health`, POST `/interpolate`, print logs |
| `model-gate` | With MLflow secrets set: `antara compare --challenger challenger --champion champion --gate` |

Also on each PR: GitGuardian secret scanning and a Vercel preview deployment.

**Deploy:**

- **API** (`deploy/deploy.sh`, settings in `deploy/.env`): checks the branch is pushed and the
  server has ≥ 4 GB free, copies the Prometheus, Grafana and API volumes to a dated backup, tags
  the running image `antara-api:rollback`, checks out the commit, rebuilds the API, recreates API,
  Prometheus and Grafana, waits for `/health`, and rolls back automatically if it fails. `--dry-run`
  only checks; `--add-user EMAIL` creates an account.
- **Web app:** Vercel builds `frontend/` (`vercel deploy --prod` from the repo root; `.vercelignore`
  uploads only the frontend).

## Serving API

FastAPI (`src/antara/serving/`). Every route except `/health`, `/v1/config` and `/v1/auth/login`
needs a JWT.

| Route | Purpose |
|---|---|
| `POST /v1/auth/login` | Sign in; Argon2 hashes, 8 h tokens, rate limits |
| `POST /v1/interpolate/indexed` | Interpolate a stored triplet, with truth and metrics |
| `POST /v1/interpolate/upload` | Interpolate two uploaded scans |
| `GET /v1/timeline/{sensor}` | Densified 15-minute sequence; NetCDF and GIF export |
| `GET /v1/nowcast/{sensor}` | Storm cells for a region, GeoJSON |
| `GET /v1/nowcast/{sensor}/regions` | Storm watch across the Indian regions |
| `GET /v1/model/info` | Served model, card, metrics, gate |
| `GET /v1/evaluation/runs` | Evaluation runs from MLflow |
| `GET /v1/explain/attribution` | SHAP and LIME results |
| `GET /v1/corpus/coverage`, `/v1/frames/{sensor}` | Corpus coverage and frame list |
| `GET /v1/monitoring/status`, `POST /v1/drift/check` | Drift |
| `GET /v1/runs` | The user's run history |
| `GET /metrics` | Prometheus |

Accounts: `antara user add|passwd|disable|enable|revoke|list`.

## Web app

https://antara-umber.vercel.app (Next.js). A demo-credentials button sits under the sign-in form.

| Page | What it does |
|---|---|
| **Overview** | Findings from the served model and corpus, key numbers, storm watch for 7 Indian regions, accuracy against gap, cloud cover over time, model in production with gate status, health, pipeline coverage, MLflow activity, drift and retraining |
| **Nowcast** | Sensor, region and number of scans; map with warning and watch boxes linked to the alert list on hover and click; country and lat/lon per cell; time in UTC and IST with scan age; GeoJSON download |
| **Corpus** | Coverage, missing scans and statistics per sensor |
| **Inference** | Pick a sensor, time and region or upload two scans; T0, T̂1 (model), T1 (truth), T2; swipe, error and SSIM views; metrics against the blend; probe with BT, cloud class, lat/lon and country; borders; data lineage; downloads; recent runs |
| **Timeline** | Video-style player of the 15-minute series; real and model frames marked on the scrubber; fullscreen; per-frame and NetCDF/GIF download |
| **Evaluation** | Metrics per sensor and gap, degradation with gap, run breakdown, printable report |
| **Model** | Model card, versions, promotion gate, explainability (SHAP, LIME) |

Everywhere: page info dialog, API status, served version, drift badge, light/dark, high contrast.

## Monitoring: Prometheus and Grafana

**Prometheus** (`docker/prometheus/`): scrapes the API's `/metrics` every 15 s, keeps 30 days
(2 GB cap), not exposed publicly.

| Type | Metrics |
|---|---|
| Counter | `http_requests_total`, `antara_logins_total`, `antara_cache_requests_total`, `invalid_bt_pixel_count_total` |
| Gauge | `antara_drift_detected`, `antara_drift_statistic`, `antara_nowcast_cells`, `antara_nowcast_active_warnings`, `antara_nowcast_coldest_top_kelvin`, `antara_model_info`, `antara_model_test_metric`, `antara_promotion_gate_passed`, `antara_frames_indexed`, `antara_latest_scan_timestamp_seconds` |
| Histogram | `inference_latency_seconds`, `http_request_duration_seconds` |
| Summary | `antara_nowcast_compute_seconds`, `http_response_size_bytes` |

| Alert | Fires when |
|---|---|
| `ApiDown` | the API cannot be scraped for 2 min |
| `HighErrorRate` | over 5% of requests return 5xx for 5 min |
| `SlowRequests` | request p95 over 2 s for 10 min |
| `SlowInference` | inference p95 over 1 s for 10 min |
| `InvalidPixelsInInputs` | inputs contain BT outside 150–350 K |
| `StormWarningActive` | a region has warning cells in the latest scan |
| `StaleScans` | the newest scan of a sensor is over 3 h old |
| `ChallengerReady` | the challenger passes the promotion gate |
| `DataDrift` | a sensor's served predictions drift from the training data for 10 min |

**Grafana** (https://grafana-antara.adixb.me, `docker/grafana/`): datasource and dashboards are
provisioned from files and read-only, so the repo is the source of truth.

- **Antara API:** request rate, 5xx ratio, latency p50/p95 per endpoint, inference latency per
  model version, memory, cache hit rate.
- **Antara Operations:** storm watch (active warnings, warnings per region, coldest top, scan
  age), served model (version, test SSIM and MAE, promotion gate, latency p50/p95, latency
  heatmap, frames per minute), data feed (scan age and count per sensor, invalid pixels, cache,
  response size), access (sign-ins by result, firing alerts), drift (sensors drifting, |z| per
  sensor and test against the threshold of 3, drift over time).

## Drift

| Where | Compares | Test |
|---|---|---|
| `antara drift-report` (retrain gate) | Scans since the last training run against earlier scans, on per-scan mean BT and cold-cloud fraction | z-test (\|z\| > 3), KS on mean BT |
| API (`/v1/drift/check`, monitoring) | Each request's BT statistics against the corpus reference | z-tests; KS (p < 0.01) and PSI (> 0.2) on BT histograms |

INSAT space pixels (180 K off the disk) are removed first so they cannot fake a shift. Live drift
is exported to Prometheus at every scrape (`antara_drift_detected`, `antara_drift_statistic`),
shown in Grafana's Drift row and alerted by `DataDrift`; it also appears in the web app's drift
badge and `/v1/monitoring/status`. Live scoring against the
next real GOES or Himawari scan ("shadow SSIM") is designed into the retrain decision but not built.

## Airflow lifecycle

### DAGs and assets

```mermaid
flowchart LR
    ingest["ingest_daily<br/>daily 03:17 UTC"] -- FRAMES --> pre["preprocess"]
    ingest -- FRAMES --> batch["interpolate_batch"]
    pre -- TRIPLETS --> retrain["retrain"]
    retrain -- CHALLENGER --> evaluate["evaluate"]
    kaggle["kaggle_ingest<br/>daily 04:23 UTC"]
    nowcast["nowcast_alerts<br/>:05 and :35"]
    report["report<br/>Mondays 05:43 UTC"]
```

| DAG | Trigger | Tasks |
|---|---|---|
| `ingest_daily` | daily 03:17 UTC | `ingest_<sensor>` (`antara sync`) → `compact_<sensor>` → `analyse` (`antara eda`), emits FRAMES |
| `preprocess` | FRAMES | `validate_<sensor>` → `features`, emits TRIPLETS |
| `retrain` | TRIPLETS, or by hand | `check_triggers` → `gate` → `train` → `register` (`@challenger`), emits CHALLENGER |
| `evaluate` | CHALLENGER | `score_champion`, `score_challenger` → `compare` |
| `interpolate_batch` | FRAMES | `densify` the newest local day to NetCDF with `@champion` |
| `nowcast_alerts` | every 30 min | `alerts` per Indian region, GeoJSON |
| `report` | weekly | `corpus` (`antara eda`) → `model_card` |
| `kaggle_ingest` | daily 04:23 UTC | push the ingest kernel to Kaggle, wait, verify the dataset |

DAGs only call the `antara` CLI, so every step can be rerun by hand.

### Retrain decision

```mermaid
flowchart TD
    t["TRIPLETS updated"] --> d["drift-report"]
    d --> f{"force in DAG config?"}
    f -- yes --> train
    f -- no --> g1{"trigger fired?<br/>drift · SSIM below floor · new data"}
    g1 -- no --> skip["skip train and register"]
    g1 -- yes --> g2{"new frames ≥ min_new_frames?"}
    g2 -- no --> skip
    g2 -- yes --> g3{"days since last run ≥ cooldown?"}
    g3 -- no --> skip
    g3 -- yes --> train["antara train"]
    train --> reg["register as @challenger"]
    reg --> ev["evaluate: score both on identical test crops"]
    ev --> cmp["compare: report per sensor and gap"]
    cmp --> human{"human review"}
    human -- approve --> promote["move @champion in MLflow"]
    promote --> api["API serves the new champion, no rebuild"]
```

Production gates (`params.yaml → retrain`): trigger on drift or SSIM below floor, at least 2,000 new
frames, 7-day cooldown. Retraining starts from scratch (RIFE from its published weights), so its
cost grows with the corpus; at scale it belongs on a GPU (Kaggle kernel) and should warm-start from
`@champion`.

### Model lifecycle across systems

```mermaid
sequenceDiagram
    participant A as Airflow
    participant K as Kaggle GPU
    participant M as MLflow
    participant C as GitHub Actions
    participant S as FastAPI on EC2
    A->>A: ingest, preprocess, drift gate
    A->>K: train (production runs) or local CPU (demo)
    K->>M: params, datasets, metrics, checkpoint
    M->>M: register @challenger
    A->>M: evaluate champion and challenger
    C->>M: compare --gate on every PR
    Note over M: human moves @champion
    S->>M: load @champion at startup
    S-->>A: drift and metrics via Prometheus
```

## Outputs and assets

| What | Where | Made by |
|---|---|---|
| Frames (float16 HDF5) and `index.csv` | `data/frames/<sensor>/` | `antara sync` |
| Corpus analysis text and plot | `outputs/eda/corpus_analysis.{txt,png}` | `antara eda` |
| Frame cache and triplet manifest | `outputs/cache/` | `antara features` |
| Run folder, `champion.pt`, checkpoints | `outputs/runs/<run>/` | `antara train` |
| Downloaded registry checkpoints | `outputs/registry/<model>-v<n>/` | evaluate, serving, nowcast |
| Model card (Markdown and JSON) | `outputs/reports/model_card_<alias>.*` | `antara model-card` |
| Storm alerts (GeoJSON) | `outputs/alerts/<sensor>/<sensor>_<region>_<time>.geojson` | `antara nowcast` |
| Densified day (CF NetCDF) | `outputs/batch/<sensor>_<date>_densified.nc` | `antara interpolate-batch` |
| Accounts and run history (SQLite) | `outputs/auth.db`, `outputs/runs.db` | API |
| Decoded-frame disk cache | `outputs/frame_cache/` | API |
| Demo copies of all the above | `outputs/demo/` | Airflow demo profile |

**In MLflow, per run:**

| Run type | Artifacts |
|---|---|
| Training | `checkpoint/champion.pt`, `checkpoints/epoch_*/`, `progress/val_triplets_epoch*.png`, `report/training_history.png`, `report/test_per_gap_vs_blend.png`, `report/test_triplets.png`, the logged PyTorch model, 9 dataset inputs |
| `eval-*-insat15-vs-insat3dr` | `cross_sensor/pairs.json`, `cross_sensor/hardest_pair.png` |
| `xai-*` | `explain/attribution.json` and SHAP/LIME plots |
| `eval-*-test` | metrics only |

## Setup

```bash
task setup                 # Python env (uv) and frontend deps
task setup-orchestrate     # adds Airflow and the Kaggle CLI
task check                 # lint, types, tests
```

- **API locally:** `task serve`; set `ANTARA_JWT_SECRET` to require sign-in, add users with
  `antara user add EMAIL`.
- **Web app:** `task fe-dev`, with `NEXT_PUBLIC_API_BASE_URL` pointing at the API.
- **Production deploy:** `deploy/deploy.sh` (see `.env.example` for `deploy/.env`).

### Airflow demo on a small dataset

The demo runs the real DAGs on the scans already on disk (14 GOES-19, 25 INSAT-3DS) in its own
MLflow experiment (`antara-demo`) and model (`antara-interpolator-demo`), so production aliases are
never touched.

```bash
python scripts/demo_bootstrap.py   # once: copies the production champion into the demo registry
scripts/start-airflow.sh           # starts Airflow, prints the URL and login
```

`params.demo.yaml` uses a 40/40/20 split so every split has triplets, 1 epoch of 20 steps on 64 px
crops, at most 3 new GOES-19 scans per ingest, and retrain gates of 3 new frames and no cooldown
with `new_data` as an extra trigger. Airflow's environment (`~/.config/antara/airflow.env`) sets
`ANTARA_PARAMS_PATH=params.demo.yaml`, `ANTARA_MLFLOW_EXPERIMENT=antara-demo`,
`ANTARA_MODEL_NAME=antara-interpolator-demo` and `ANTARA_OUTPUTS_ROOT=outputs/demo`, with at most 2
tasks at a time.

- Trigger `ingest_daily`: new scans flow through preprocess → retrain; with no new frames since the
  last training run, retrain stops at its gate.
- Trigger `retrain` with `{"force": true}`: training, registration and evaluation finish in a few
  minutes, and `compare` reports the 1-epoch model as worse than the champion, as expected.
