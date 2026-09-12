# Proposal

## 1 · Title

**Antara, A Production MLOps Pipeline for Temporal Densification of Geostationary Thermal-Infrared
Satellite Imagery**

## 2 · Problem

Geostationary satellites image on a fixed cadence: INSAT-3DR/3DS every 30 min, GOES-19 and
Himawari-9 every 10. Too coarse for cyclone intensification, thunderstorm initiation, fire fronts:
a convective cell can develop substantially between two consecutive INSAT frames, unobserved.
Classical optical flow fails on cloud fields, which form, dissipate and deform non-rigidly,
violating brightness constancy. Output is blurred and artefact-ridden.

- **ML problem**: given TIR frames at T₀ and T₂, synthesize T₁ → 30 → 15 → 7.5 min, no new hardware
- **MLOps problem (what is graded)**: the production lifecycle around it. Versioned data, tracked
  experiments, gated registry, automated pipeline, containerized API, monitoring, governance

## 3 · Input

Single-channel thermal IR, ~10.3–10.8 µm, brightness temperature in Kelvin. Frame pair (T₀, T₂),
each `(1, H, W)` float32 normalized to [0,1]. 256² random crops for training; full ROI or tiled
full disk at inference. Formats `.nc` (GOES ABI L1b), `.h5` (INSAT MOSDAC), `.npz`. API takes a
multipart T₀ + T₂ upload with an optional GT midpoint for validation.

Conversions from public documentation: GOES radiance→BT via Planck inversion with per-file
coefficients; INSAT counts→BT per MOSDAC product docs; Himawari-9 already Kelvin.

## 4 · Output

Synthesized T₁ on the same grid, BT in Kelvin, exported as `.nc` (PS-12 requires it). Derived: flow
field, error map, SSIM heatmap, divergence. Sequence mode densifies N frames → 2N−1. Time-lapse
animation, original vs interpolated. Per-frame metrics + comparison plots as PDF.

## 5 · Dataset

Ingested fresh from primary sources; own corpus and window selection. Per-sensor access,
calibration, licences and measured storage: [`DATASET_SOURCES.md`](DATASET_SOURCES.md).

| Source | Band | Cadence | Role |
|---|---|---|---|
| GOES-19 ABI | Ch13, 10.3 µm | 10 min | high-cadence supervision, no credentials needed |
| Himawari-9 AHI | B13, 10.4 µm | 10 min | high-cadence supervision |
| INSAT-3DS/3DR | TIR1, 10.8 µm | 30 min | **operational target** |

**Supervision** is free from the 10-min sensors: feed the outer two of three consecutive frames,
supervise against the middle.

**Gap-duration domain shift.** Three consecutive 10-min frames give a 20-min input gap; INSAT's
task is 30 min. That is a shift in displacement magnitude, not just sensor. Mitigations, measured
rather than assumed: mixed-stride triplets (20/40/60 min), gap duration as a conditioning input,
and A2's continuous `t`. Metrics are reported per gap duration, since an aggregate hides it.

**Event windows**, three regimes so the per-regime fairness analysis has one each: a pre-monsoon
convective outbreak, a severe convective event, and Cyclone Ditwah in the Bay of Bengal. Fixed in
`params.yaml` and verified against the live sources. Himawari has no data for the Ditwah window, so
that regime is GOES-only.

**Split**: chronological, cut at whole event-window boundaries (D-5).

**Budget**: a GOES-19 full-disk frame stores at ~21 MB after float16 compression, so 10-min cadence
is ~3 GB/day per sensor. `ingest.max_stored_gb` and `ingest.min_free_gb` bound a run. If MOSDAC is
unavailable, GOES and Himawari carry on with the INSAT gap stated as a limitation.

Corpus size `TBD`.

## 6 · ML Approach

Three own architectures, from scratch (`design.md §2`): **A1** pyramidal flow + synthesis
(primary), **A2** continuous temporal field querying any t in one pass, **A3** A1 plus an advection
residual.

Baselines: frame repetition, linear blend, Farnebäck, TV-L1, plus RIFE and IFRNet zero-shot from
published checkpoints.

Metrics, SSIM, PSNR, MSE, MAE (K), FSIM, plus two cloud-motion measures because pixel error can
look fine while a cell sits in the wrong place:

- **Cloud Dice at 240 K** (deep convective, operationally urgent) **and 260 K** (mid-level),
  reported separately
- **Flow consistency, not accuracy**: no ground-truth flow exists, so the reference is classical
  flow on the GT pair. Measures agreement with a classical estimator; must be labelled that way
- **Centroid shift** of the 240 K mask: needs no flow reference, directly captures displacement

All results `TBD`. Expected to beat linear blend and classical flow comfortably, and possibly not
zero-shot RIFE/IFRNet.

## 7 · Tools and Tech Stack

**Core**: Python ≥3.11 with `uv` and Task; PyTorch (CPU wheels locally, CUDA on Kaggle); NumPy + xarray;
netCDF4 + h5py; OpenCV (baselines only); scikit-image + piq (metrics); pydantic-settings +
`params.yaml`; TypeScript + Next.js + Tailwind; shadcn/ui + lucide-react; Recharts + Leaflet;
three/react-three-fiber for the sensor-context globe only (`design.md §3`).

**MLOps**: DVC (pipeline definition and lineage; Kaggle Dataset is bulk storage, D-1a) ·
Pandera · MLflow tracking + registry, self-hosted and internet-reachable · Airflow, 7 DAGs ·
GitHub Actions · FastAPI + Uvicorn · Docker + Compose, 7 services · Prometheus +
Grafana · SciPy KS + PSI for drift · SHAP + LIME on a scikit-learn surrogate · ruff, ty, pytest ·
Kaggle CLI for kernel and dataset publishing.

**Compute**: Kaggle for GPU training and preprocessing (free; SageMaker free tier has no GPU) ·
Kaggle Dataset for bulk storage · local Compose for the graded stack · small always-on VPS for
MLflow behind nginx basic auth + HTTPS · SageMaker for the cloud demonstration (D-4).

**Not used**: Kubernetes (Compose suffices; not in the syllabus) · Kubeflow (Airflow is the named
tool) · Weights & Biases (Unit II mandates MLflow, and operating our own server is the graded
skill) · Terraform (no persistent cloud infrastructure) · diffusion or large video transformers
(orders of magnitude more data and compute than a term allows).

## 8 · Architecture

```
 NOAA S3 ─┐
 MOSDAC  ─┼─▶ ingest ─▶ validate ─▶ calibrate ─▶ features ─▶ split ─▶ DVC-versioned
 JAXA    ─┘           (Pandera)   (Planck/counts)  (norm, crop,   (chronological,
                                                     triplets)     event-boundary)
        └────────────── Airflow orchestrates ──────────────┘         │
                                                                     ▼
 params.yaml ─▶ launcher ─▶ Kaggle GPU ─▶ checkpoint + metrics ─▶ hosted MLflow
                                                                     │
                                                       SSIM gate ────┤
                                                                     ▼
                                                          Model Registry
                                                                     │
 Next.js UI ─▶ FastAPI (Docker) ─▶ model ─▶ T₁ + flow + metrics ◀────┘
                    ├── real-time: POST /interpolate
                    └── batch: 24 h backfill → .nc
                            │
                    /metrics ─▶ Prometheus ─▶ Grafana
                                    └─▶ drift (KS/PSI) + online SSIM ─▶ alerts

 CI: ruff · ty · pytest · SSIM fixture gate · GHCR push · promote
```

DVC stages and Airflow tasks invoke the same CLI entrypoints, one implementation, two drivers, no
second copy of pipeline logic to drift.

## 9 · Deployment

Three environments, same images, different configuration (D-11).

**Local**, the graded stack: `docker compose up` brings up api (8000), frontend (3000), mlflow
(5000), postgres (5432), airflow (8080), prometheus (9090), grafana (3001). The Compose stack is
not written yet; Airflow currently runs from `task airflow-up`.

**Hosted**: the small always-on host already required for MLflow (D-1a) also serves the API behind
Caddy or nginx for TLS.

| Service | Public | Why |
|---|---|---|
| `api` | `api.<domain>` | the frontend and the examiner need it |
| `mlflow` | `mlflow.<domain>` | Kaggle kernels log to it (D-1a) |
| airflow, prometheus, grafana | **no**, SSH tunnel | operator tools |

**Frontend**: Next.js on Vercel's free tier, `NEXT_PUBLIC_API_BASE_URL` pointing at
`api.<domain>`. Vercel is HTTPS-only, so a browser blocks `fetch` to an HTTP origin as mixed
content: TLS on the API stops being optional once the frontend is hosted, and CORS names the Vercel
origin rather than `*`.

**Public exposure revises D-8.** Localhost-bound and unauthenticated holds for local development,
not here: a public inference endpoint is a compute drain anyone can trigger, and CPU inference takes
seconds. Before exposure: API key on `POST /interpolate` and `/sequence` checked in middleware, rate
limit per key and per IP, request size cap, MLflow behind basic auth. Recorded as D-12.

**Modes**: real-time `POST /interpolate` on the latest two frames, sub-second target on CPU at 256².
Batch `interpolate_batch` densifies 24 h of INSAT frames to `.nc`. The API loads from the registry by
alias, so promotion swaps the served model with no rebuild. SageMaker covers the cloud
demonstration (D-4).

**Out of scope**: no HA, no autoscaling, no CDN, single region. The host is a single point of failure
for MLflow and the API; a kernel then falls back to local logging (D-1a) and the demo runs from
Compose.

**Done means** a clean clone plus `task setup && docker compose up` reproduces the stack; `dvc repro`
rebuilds the corpus; the SSIM gate blocks a regressing checkpoint; Grafana shows live latency and
quality; the hosted API answers a real request over HTTPS from the Vercel frontend; every syllabus
unit maps to a working artifact.
