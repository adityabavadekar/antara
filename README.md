# Antara

[**Live demo**](https://antara-umber.vercel.app) · [Try interpolation](https://antara-umber.vercel.app/inference) · [Screenshots](#screenshots) · [Quickstart](#quickstart)

Temporal densification of geostationary thermal-infrared satellite imagery. Takes frames at
T₀ and T₂ and synthesizes T₁, raising effective temporal resolution from 30 to 15 to 7.5 minutes.

![Antara thermal-infrared frame synthesis: T0 and T2 into T1](docs/cover.png)

The deliverable is the production lifecycle around the model: versioned data, tracked experiments,
a gated registry, an orchestrated pipeline, a containerized API, monitoring, and governance.

The demo replays seven recorded INSAT-3DS and GOES-19 scenes from EC2. Open **Inference**
and select **Swipe** to compare a prediction with the observed midpoint. No sign-in is required.

The [demo branch](https://github.com/adityabavadekar/antara/tree/demo) serves recorded
results and historical storm warnings. MLflow and Grafana open as screenshots.
For uploads and new predictions, [run Antara locally](#quickstart).

## Screenshots

On 10 September 2026, INSAT-3DS observed Central India at 04:30, 05:00, and 05:30 UTC.
Antara used the first and last frames to reconstruct the 05:00 image. On this 512 × 512 crop,
the champion model scored **0.860 SSIM** against the observed midpoint, compared with
**0.758** for a linear blend.

![Interpolation workspace showing the reconstructed thermal image and all eight metrics against the linear blend](docs/screenshots/antara-interpolation.png)

| Antara overview | Grafana operations |
|---|---|
| [![Served model, storm warnings, and accuracy by gap](docs/screenshots/antara-dashboard.png)](docs/screenshots/antara-dashboard.png) | [![Regional storm warnings and model metrics on 30 November 2026](docs/screenshots/grafana-operations.png)](docs/screenshots/grafana-operations.png) |
| **MLflow training runs** | **MLflow model registry** |
| [![Experiment runs and their input datasets](docs/screenshots/mlflow-runs.png)](docs/screenshots/mlflow-runs.png) | [![Champion and challenger versions of antara-interpolator](docs/screenshots/mlflow-registry.png)](docs/screenshots/mlflow-registry.png) |

These screenshots use data restored from the EC2 deployment. The interpolation ran locally,
so its latency reflects the local machine. See [Models](#models) for test-set scores.

## Architecture

![Antara MLOps architecture](docs/architecture.png)

## Data sources

| Sensor | Cadence | Role |
|---|---|---|
| GOES-19 and Himawari-9 | 10 min | Training |
| INSAT-3DS | 30 min | Interpolation target |
| INSAT-3DR | 30 min, offset by 15 min | Midpoint validation only |

The [dataset](docs/DATASET_SOURCES.md#data-credits) contains 1,327 scans from NOAA, JMA and
[MOSDAC/SAC/ISRO](https://mosdac.gov.in) collected on 2–10 September 2026.

## Models

All models take two brightness-temperature frames (180–330 K), a target time position, and the
gap length in minutes, scored on the same 445-triplet test split ([full runs](docs/MLOPS.md#key-runs-and-comparison)).

| Model | Architecture | Test SSIM ↑ | MAE ↓ | Role |
|---|---|---|---|---|
| Linear blend | `(T₀ + T₂) / 2` | 0.812 | 2.53 K | Baseline |
| FlowGapNet | 3-level optical flow + occlusion warp | 0.899 | 1.77 K | From-scratch flow (`a1_pyramid`) |
| GapUNet | U-Net residual over time-weighted blend | 0.910 | 1.67 K | `v3` (`v1` `@champion`: 0.883 / 1.94 K) |
| RIFENet | RIFE v4.26 fine-tuned on single-band TIR | **0.917** | **1.58 K** | `v4` `@challenger` (3.28 K on 15-min 3DR) |

## Quickstart

Run these commands from the repository root. You'll need **uv**, **Task**, **Node.js**
and **pnpm**. `task setup` installs both Python and frontend dependencies.

<details>
<summary>Install the tools on Linux, macOS or Windows</summary>

On Linux with Node.js, npm and Snap installed, run

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
sudo snap install task --classic
npm install -g pnpm@11.15.1
```

On macOS with Homebrew, run

```bash
brew install uv go-task node pnpm
```

On Windows, run these commands in PowerShell

```powershell
winget install --id astral-sh.uv -e
winget install --id Task.Task -e
winget install --id OpenJS.NodeJS.LTS -e
winget install --id pnpm.pnpm -e
```

Open a new terminal after installation.

</details>

### 1. Install dependencies

```bash
task setup
```

To verify the installation, run `task check` **before enabling sign-in**. It checks
linting, Python and frontend types, and unit tests. Some API tests expect anonymous access.

### 2. Enable local sign-in

If unset, add the generated line to `.env` in the project root.

```bash
uv run python -c "import secrets; print('ANTARA_JWT_SECRET=' + secrets.token_urlsafe(48))"
```

Create an account with a password of at least 12 characters.

```bash
uv run antara user add demo@example.com
```

### 3. Start the API and web app

Start the API.

```bash
task serve
```

Check [API health](http://127.0.0.1:8000/health), then start the frontend while the API is running.

```bash
task fe-dev
```

Open [localhost:3000](http://localhost:3000) and sign in with `demo@example.com` and
your password. You should land on **Overview**.

A fresh checkout has no satellite frames, trained weights or MLflow history. The API
falls back to a baseline without a checkpoint. See [Commands](#commands) to ingest
frames and [the MLOps guide](docs/MLOPS.md) for training and model registration.

<details>
<summary>Troubleshooting local setup</summary>

| Symptom | What to check |
|---|---|
| API tests return HTTP 401 after enabling sign-in | On Linux or macOS, run `env ANTARA_JWT_SECRET= task check`. This leaves your `.env` and running API unchanged. |
| `antara: command not found` | Run `uv run antara --help` from the repository root. |
| Sign-in reports that auth is disabled | Set `ANTARA_JWT_SECRET` in the root `.env` and restart `task serve`. |
| API unreachable | Check [health](http://127.0.0.1:8000/health). If you changed the API port, update `NEXT_PUBLIC_API_BASE_URL` in `frontend/.env.local` and restart `task fe-dev`. |
| Monitoring panels are empty | The two local servers do not start MLflow or Prometheus. See [the MLOps guide](docs/MLOPS.md). |

</details>

## Commands

| Area | Command | Purpose |
|---|---|---|
| Discovery | `task --list` | List all workspace tasks |
| | `uv run antara --help` | List all CLI subcommands |
| Data | `uv run antara sync --window cyclone_ditwah_bob --limit 6` | Ingest, calibrate, and index frames |
| | `uv run antara eda` | Coverage, gap, and triplet-yield plots |
| | `uv run antara publish` | Publish frames to Kaggle Datasets |
| Kaggle | `task setup-orchestrate` | Install Airflow and Kaggle CLI |
| | `task kaggle-sync` | Publish source and push kernel |
| | `task kaggle-run` | Run remote ingest and verify output |
| Airflow | `task airflow-up` | Start scheduler and UI on :8080 (WSL on Windows) |
| | `task airflow-down` | Stop Airflow services |
| Auth | `uv run antara user add <email>` | Create API user when JWT auth is enabled |

See [`.env.example`](.env.example) for environment variables and [`params.yaml`](params.yaml) for pipeline configuration.

## Documents

| Document | Contents |
|---|---|
| [`docs/MLOPS.md`](docs/MLOPS.md) | End-to-end MLOps lifecycle, deployment, metrics, CI/CD, serving, monitoring |
| [`docs/DATASET_SOURCES.md`](docs/DATASET_SOURCES.md) | Per-sensor access, calibration, licence, windows, storage |
| [`airflow/dags/README.md`](airflow/dags/README.md) | Seven Airflow DAGs wrapping the CLI |
