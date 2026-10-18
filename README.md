# Antara

Temporal densification of geostationary thermal-infrared satellite imagery. Takes frames at
T₀ and T₂ and synthesizes T₁, raising effective temporal resolution from 30 to 15 to 7.5 minutes.

The deliverable is the production lifecycle around the model: versioned data, tracked experiments,
a gated registry, an orchestrated pipeline, a containerized API, monitoring, and governance.

## Setup

Three tools: **uv** (Python and dependencies), **Task** (the task runner), **pnpm** (frontend
only). uv installs its own Python, so Python is not a prerequisite.

### 1. Install the tools

Linux:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
sudo snap install task --classic
sudo npm install -g pnpm
```

macOS:

```bash
brew install uv go-task pnpm
```

Windows, in PowerShell:

```powershell
irm https://astral.sh/uv/install.ps1 | iex
winget install --id Task.Task -e
winget install --id pnpm.pnpm -e
```

Open a new terminal afterwards, so the new commands are on your PATH.

### 2. Install the project

```bash
task setup
cp .env.example .env
```

### 3. Check it works

```bash
task check
```

This should end with `passed`. If it does, everything below will work.

Task ships a POSIX shell interpreter, so tasks work on Windows without WSL. Airflow is the
exception and needs WSL, see [Orchestration](#orchestration).

### 4. Find your way around

```bash
task --list                      # every task, with descriptions
uv run antara --help             # every command
uv run antara config             # where data will be written
```

**Commands start with `uv run`.** `task setup` puts `antara` inside `.venv/`, and `uv run` finds it
there, so nothing is installed globally and there is no virtualenv to activate. Plain `antara` will
say "command not found"; that is expected.

Nothing in `.env` is needed to start. `MOSDAC_*` unlocks INSAT; without it GOES and Himawari still
run. `MLFLOW_TRACKING_URI` matters once training begins. Kaggle uses its own credentials, not
`.env`.

## Data pipeline

`antara sync` is the whole loop: list, fetch, calibrate, index, prune, report. Indexed frames are
skipped, so a killed run resumes and a re-run costs only the listing.

```bash
uv run antara config             # resolved environment and paths
uv run antara sync --window cyclone_ditwah_bob --limit 6
uv run antara eda                # coverage, gaps, triplet yield, plots
uv run antara publish            # to a per-sensor Kaggle Dataset
```

Windows, cadences, concurrency and storage limits live in `params.yaml`. `ingest.min_free_gb` and
`ingest.max_stored_gb` stop a run on a granule boundary rather than filling the disk; keep the
ceiling reachable on the smallest host you use, or the floor trips first and an unattended run
fails instead of stopping cleanly.

## Kaggle

Bulk ingestion runs there: 20 GB of working space, and `/kaggle/working` is wiped at session end,
so publishing is what makes a run durable.

**It publishes under your own account, not anyone else's.** Nothing is hardcoded.

### 1. Get a token

Sign in at kaggle.com → Settings → API → **Create New Token**. It downloads `kaggle.json`.

### 2. Put it where the CLI looks

`~/.kaggle/kaggle.json`, or `%USERPROFILE%\.kaggle\kaggle.json` on Windows.

### 3. Install the CLI and confirm who you are

```bash
task setup-orchestrate
task kaggle-check                # prints the account you are logged in as
```

### 4. Run it

```bash
task kaggle-sync                 # publishes the source, pushes the kernel
task kaggle-run                  # runs it, waits, verifies the dataset landed
```

You end up owning `<you>/antara-source` and `<you>/antara-<sensor>-frames`. The owner is
`publish.owner` in `params.yaml`, else `KAGGLE_USERNAME`, else whoever `task kaggle-check` reports.

Kernels themselves need no credentials, since a kernel's Kaggle CLI is already authorized. For INSAT,
add `MOSDAC_USERNAME` and `MOSDAC_PASSWORD` under Add-ons → Secrets on the notebook.

## Orchestration

Airflow is a separate install, since nothing in `src/antara/` imports it.

```bash
task setup-orchestrate
task airflow-up                  # scheduler, dag-processor, web UI on :8080
task airflow-down
```

**On Windows, run this under WSL.** Airflow has no Windows build. The DAGs still lint and pass
their tests natively, and `task kaggle-run` does the ingest on Kaggle, so WSL is only needed to
drive a scheduler.

Seven DAGs, each a thin wrapper over an `antara` CLI command. See
[`airflow/dags/README.md`](airflow/dags/README.md). They start paused.

## API and frontend

```bash
task serve                       # http://127.0.0.1:8000, /health and /docs
task fe-dev                      # http://localhost:3000
```

Point the frontend at the API with `frontend/.env.local`:

```
NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000
```

`PORT=8123 task serve` if 8000 is taken.

### Sign-in

With `ANTARA_JWT_SECRET` set, every API route except `/health` and `/v1/config` needs a token, and
the frontend redirects to `/login`. There is no sign-up; accounts are managed from the CLI (inside
the API container in production: `docker exec -it antara-api antara user add <email>`).

```bash
antara user add analyst@example.org     # prompts for a password, 12+ characters
antara user passwd | disable | enable | revoke <email>
antara user list
```

Tokens are HS256 JWTs valid for 8 hours. `revoke`, `passwd` and `disable` end existing sessions.

## Documents

| Document | Contents |
|---|---|
| [`docs/rules-and-decisions.md`](docs/rules-and-decisions.md) | Syllabus mapping · decisions · milestones |
| [`docs/proposal.md`](docs/proposal.md) | Problem, data, approach, stack, architecture, deployment |
| [`docs/design.md`](docs/design.md) | Repo structure, models, frontend spec, responsible AI |
| [`docs/frontend-features.md`](docs/frontend-features.md) | Frontend features, mechanics, accessibility |
| [`docs/DATASET_SOURCES.md`](docs/DATASET_SOURCES.md) | Per-sensor access, calibration, licence, windows, storage |

## If something breaks

| Message | Fix |
|---|---|
| `antara: command not found` | prefix it with `uv run` |
| `task: command not found` | install Task, see Setup |
| `pnpm is missing` | `npm install -g pnpm` |
| `N GB free, below the … floor` | free disk, or lower `ingest.min_free_gb` |
| `no Kaggle account` | `task kaggle-check`, then see Kaggle |
| `MOSDAC_USERNAME/... not set` | expected without credentials; INSAT is skipped |

## Status

| Part | State |
|---|---|
| Data pipeline | Three sensors ingest, append-only resumable index, window-aware EDA, versioned Kaggle datasets |
| Training | `antara train`: GapUNet and a flow-based pyramid (`a1_pyramid`), chronological splits, per sensor x gap metrics against the linear blend, all tracked in MLflow |
| Registry | `antara-interpolator` with `champion` / `challenger` aliases; `compare --gate` is the CI model gate |
| Serving | FastAPI on EC2 behind nginx: indexed and upload interpolation, timeline, NetCDF/GIF export, drift, model card; Redis cache; Prometheus + Grafana |
| Frontend | Next.js on Vercel, all display constants from `/v1/config` |
| Orchestration | Seven Airflow DAGs over the CLI; not deployed, run locally with `task airflow-up` |
| Pipeline | `dvc.yaml`: validate → features → train → evaluate, `dvc repro` |
| Alerts | Prometheus rules in `docker/prometheus/alerts.yml` (API down, 5xx rate, latency, invalid pixels) |

Not built: shadow SSIM on the high-cadence sensors, the a2/a3 architectures.
