# Antara: features, MLOps stack and lifecycle

Antara turns INSAT-3DS thermal-infrared scans (every 30 min) into a 15-minute series by
synthesizing the missing middle frame, and uses that series for storm nowcasting over India.

Architecture diagram: [`architecture.html`](architecture.html). INSAT ground truth:
[`insat-ground-truth.html`](insat-ground-truth.html).

## Features

| Feature | Where |
|---|---|
| Frame interpolation (T0, T2 → T̂1) with truth, blend, error and SSIM views | Web: Inference · API `POST /v1/interpolate/indexed` |
| 15-minute timeline player, per-frame download, NetCDF/GIF export | Web: Timeline · `GET /v1/timeline/{sensor}` |
| Storm nowcast: rapid cloud-top cooling cells, warnings and watches, GeoJSON | Web: Nowcast, home Storm watch · `GET /v1/nowcast/{sensor}` |
| Country borders, lat/lon and country readout on every frame | Web: all frame views · `src/antara/serving/places.py` |
| Data lineage for every frame (file, granule, checks) | Web: right rail · `src/antara/serving/provenance.py` |
| Per-user run history | Web: Inference · `GET /v1/runs` |
| Model card, metrics per sensor and gap, promotion gate status | Web: Model, Evaluation |
| Explainability: SHAP and LIME on when the model fails | Web: Model → Explainability · `antara explain` |
| Drift badge and monitoring | Web top bar · `GET /v1/monitoring/status` |
| Sign-in (JWT), demo credentials, high contrast, light/dark | Web |

## MLOps stack: what, where, why

| Tool | Where it runs | Why |
|---|---|---|
| **Kaggle Datasets** | Kaggle | Versioned storage for the frames (one dataset per sensor); free and reproducible |
| **DVC** | repo (`dvc.yaml`, `dvc.lock`) | Pipeline stages and input hashes, so a result traces to its data, code and params. Frames are versioned on Kaggle, not in a DVC remote |
| **Kaggle GPU (T4)** | Kaggle notebooks / kernels | Free GPU for training; `notebooks/train_kaggle.ipynb` |
| **PyTorch** | training and serving | GapUNet, FlowGapNet and RIFE models (`src/antara/training/model.py`) |
| **MLflow** | EC2 (Docker, Postgres backend) | Experiment tracking, datasets, artifacts and the model registry with `@champion` / `@challenger` aliases |
| **Airflow 3** | local machine | Orchestrates ingest → preprocess → retrain → evaluate, plus nowcast and reports (`airflow/dags/`) |
| **GitHub Actions** | GitHub | Lint, types, tests on Linux and Windows, Docker smoke test, and the model gate (`compare --gate`) |
| **FastAPI** | EC2 (Docker) | Serves the `@champion` model; reloads on alias change, no rebuild |
| **Redis** | EC2 (Docker) | Response cache for inference, timeline and nowcast (falls back to memory) |
| **NGINX + TLS** | EC2 host | Only public entry; everything else binds to localhost |
| **Prometheus** | EC2 (Docker) | Scrapes `/metrics` every 15 s; 8 alert rules (`docker/prometheus/`) |
| **Grafana** | EC2 (Docker) | Two dashboards provisioned from the repo: API and Operations |
| **Next.js on Vercel** | Vercel | Web app; talks to the API with the user's token |
| **Docker Compose** | EC2 | One file for the whole serving stack; `deploy/deploy.sh` deploys with backup and rollback |

Prometheus metric types in use: Counter (requests, sign-ins, cache), Gauge (storm cells, served
model, scan age), Histogram (inference latency), Summary (nowcast compute time).

## Model training

- **Data:** GOES-19 C13 and Himawari-9 B13 every 10 min, INSAT-3DS TIR1 every 30 min, as
  brightness temperature in kelvin.
- **Triplets:** three consecutive real scans; the model sees the outer two and is scored on the
  real middle one. Gaps 20, 40, 60 min (INSAT: 60 only). INSAT-3DR scans at the 3DS midpoints
  and gives a real 15-minute check.
- **Split:** chronological per sensor, 70 / 10 / 20. A triplet must lie inside one window.
- **Training:** random 256 px crops, flips and time reversal; loss L1 + 0.2 SSIM + 0.1 gradient;
  AdamW with one-cycle, early stopping on validation SSIM.
- **Tracking:** every run logs params, the 9 dataset splits, time windows, metrics per sensor and
  gap, sample images and the checkpoint to MLflow, then registers as `@challenger`.

| Version | Run | Model | Test SSIM | MAE |
|---|---|---|---|---|
| v1 `@champion` | e1-all-sensors | GapUNet | 0.883 | 1.94 K |
| v2 | e6-crop384 | GapUNet, 384 px | 0.884 | 1.92 K |
| v3 | e8-gapunet-long | GapUNet, 30 epochs | 0.910 | 1.67 K |
| v4 `@challenger` | e11-rife-finetune | RIFE v4.26 fine-tuned | 0.917 | 1.58 K |

Linear blend baseline: 0.812 / 2.53 K. On 48 real 15-minute INSAT pairs (3DR truth): v4 3.28 K,
blend 3.40 K.

## Lifecycle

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

- DAGs are chained by Airflow **assets**: a DAG runs when the data it needs appears, not at a guessed time.
- **retrain** proceeds only if all three gates pass: a trigger (drift, SSIM below floor, or new
  data where enabled), enough new frames, and the cooldown. Trigger it by hand with config
  `{"force": true, "reason": "..."}`.
- **Drift** (`antara drift-report`): frames that arrived since the last training run are compared
  with the earlier ones on per-scan statistics (mean BT, cold-cloud fraction): z-tests (|z| > 3)
  and a KS test on mean BT. The API separately z-tests each request's BT against the corpus and
  shows the result in the drift badge and Grafana.
- **evaluate** scores champion and challenger on identical test crops; CI's model gate fails a
  challenger that is worse on any sensor-gap case.
- **Promotion is manual:** move `@champion` in MLflow. The API serves the new alias without a rebuild.

## Setup

```bash
task setup                 # Python env (uv) and frontend deps
task setup-orchestrate     # adds Airflow and the Kaggle CLI
task check                 # lint, types, tests
```

- **API locally:** `task serve`; set `ANTARA_JWT_SECRET` to require sign-in, add users with `antara user add EMAIL`.
- **Frontend:** `task fe-dev`, with `NEXT_PUBLIC_API_BASE_URL` pointing at the API.
- **Production deploy:** `deploy/deploy.sh` (needs `deploy/.env`, see `.env.example`).
- **Train on Kaggle:** run `notebooks/train_kaggle.ipynb` with the source and frame datasets
  attached and MLflow secrets set; the run appears in MLflow.

### Airflow demo on a small dataset

The demo runs the real DAGs on a few GOES-19 scans in its own MLflow experiment (`antara-demo`)
and model (`antara-interpolator-demo`), so production aliases are never touched.

```bash
python scripts/demo_bootstrap.py   # once: copies the production champion into the demo registry
scripts/start-airflow.sh           # prints the URL and login
```

The demo profile (`params.demo.yaml`) uses the scans already on disk (14 GOES-19, 25 INSAT-3DS),
a 40/40/20 split so every split has triplets, 1 epoch of 20 steps on 64 px crops, and retrain
gates of 3 new frames and no cooldown, with `new_data` as an extra trigger.

Airflow's environment (`~/.config/antara/airflow.env`) sets `ANTARA_PARAMS_PATH=params.demo.yaml`,
`ANTARA_MLFLOW_EXPERIMENT=antara-demo`, `ANTARA_MODEL_NAME=antara-interpolator-demo` and
`ANTARA_OUTPUTS_ROOT=outputs/demo`. Trigger `ingest_daily`: it downloads up to 3 new GOES-19 scans
and the asset chain runs preprocess → retrain → evaluate. With no new frames since the last
training run, retrain stops at its gate. Trigger `retrain` with `{"force": true}` to run training,
registration and evaluation in a few minutes; `compare` then reports the 1-epoch
model as worse than the champion, which is the expected outcome.
