# Rules, Syllabus, Decisions

Course: I3203D Machine Learning and Operations. Project area #1, complete MLOps pipeline.

---

# 1 · Syllabus Mapping

| # | Practical | Deliverable | Unit / CO |
|---|---|---|---|
| 1 | DVC versioning | `dvc.yaml`, tracked corpus, remote | II · CO2 |
| 2 | MLflow tracking | server + registry, A1/A2/A3 + baselines | II · CO2 |
| 3 | Feature pipeline | `src/antara/data/` | II · CO3 |
| 4 | Airflow | 7 DAGs | III · CO4 |
| 5 | FastAPI | `src/antara/serving/` | IV · CO5 |
| 6 | Docker | `docker/` + compose | IV · CO5 |
| 7 | CI/CD | lint, types, tests, SSIM gate | III · CO4 |
| 8 | Prometheus + Grafana | exporters, alerts, dashboards | IV · CO5 |
| 9 | SHAP/LIME | `src/antara/explain.py` | V · CO6 |
| 10 | SageMaker | `sagemaker/`, CPU-scoped | VI · CO5 |
| 11 | Mini project | the repo + final report | - |

**Unit I · Lifecycle (CO1)** has no practical: `docs/lifecycle.md` covers SDLC vs ML lifecycle
using our own two halves (frontend deterministic and git-versioned, model non-deterministic and
versioned as code + data + params + checkpoint) with real commits, DAG runs and MLflow run IDs.
Includes what we abandoned and why: software rarely discards a working component, ML routinely
does.

**Unit V · Responsible AI (CO6)**: `design.md §4`.

**Unit VI** adds a written comparison of SageMaker against Vertex and Azure ML, framed as disaster
nowcasting.

---

# 2 · Decisions

Each decision, its reason, and its cost.

- **D-1 · Kaggle for GPU training.** One parameterized launcher rather than a script per
  experiment. Kaggle GPU is free; SageMaker's free tier has none. Cost: training is not
  containerized.
- **D-1a · Self-hosted MLflow**, on a small always-on host so Kaggle kernels log live over HTTPS
  and a diverging run dies at epoch 5 instead of burning quota. Basic auth is mandatory, since
  MLflow ships with none and an exposed server is world-writable. Runs log
  `data_git_commit_id`, `dataset_version` and `git_sha` as params rather than a dataset name,
  because a Kaggle slug can be re-uploaded. If the host is unreachable the kernel logs locally.
- **D-2 · CI gates, Airflow retrains.** CI runs lint, types, tests and a smoke gate on three
  committed fixture triplets. Free runners are CPU-only with a 6 h cap, so retrain-on-push would be
  a false claim.
- **D-2a · Retraining is conditional and stops at `challenger`.** The `retrain` DAG fires on drift or a
  shadow-SSIM breach, **and** `min_new_frames` of new data, **and** past `cooldown_days`. It
  registers a `challenger` and stops. Unconditional scheduled retraining burns compute and can
  silently make the model worse; these three gates are the difference between automated retraining
  and an automated regression.
- **D-2b · Promotion is evaluate, approve, deploy.** Three ordered steps: score the candidate,
  check the SSIM gate **and** an explicit `approved` tag, then move the `champion` alias. Passing
  the metric is not enough, so nothing serves automatically.
- **D-3 · SHAP over scene statistics, plus visual XAI.** SHAP on raw pixels of an image-to-image
  regressor is near-meaningless; over scene statistics it answers *when does this fail?*
- **D-4 · SageMaker scoped to CPU.** Studio, a training job on a downscaled subset, an endpoint,
  submitting the same `antara train` entrypoint. The free tier has no GPU.
- **D-5 · Chronological splits at whole window boundaries.** Consecutive frames are minutes apart,
  so a random split leaks and inflates SSIM into a meaningless number. No window straddles a
  boundary; 70/15/15 by frame count, at least one window per sensor per split or the per-sensor
  analysis has nothing to compare. **The project's most important correctness constraint**, encoded
  in `params.yaml` and asserted in a test.
- **D-6 · Artifacts stay out of git.** DVC for datasets, MLflow for models, animations regenerated.
  Exception: `tests/fixtures/`, three triplets under 5 MB, so CI needs no DVC pull.
- **D-7 · Three architectures, A1 as the floor.** Genuinely different designs rather than three
  widths. Every downstream deliverable depends on A1 alone; A3 is a `λ_advect` sweep on top, and A2
  is a stretch whose non-convergence is recorded as a negative result.
- **D-7a · A route must show what the operator tools cannot.** Six routes. Withdrawn: anything
  re-implementing MLflow's run browser, Airflow's DAG list or Grafana's charts, since a hand-rolled
  table is weaker evidence than the tool it imitates. Kept: corpus coverage, the fairness breakdown,
  the densified sequence, and governance.
- **D-8 · No API auth locally**, since the stack binds to localhost. This stops applying the moment
  the API is public, which D-12 covers.
- **D-9 · Institutional UI**: light, dense, government-portal, WCAG 2.1 AA. Flat by rule, with
  transitions permitted only on interactive affordances, because a comparison viewport without
  motion feedback is harder to operate. Icons rather than emoji, which render per-platform and
  carry no accessible name.
- **D-11 · Scalability is a config change.** The shared-CLI architecture gives every component a
  production swap touching configuration only: Kaggle→SageMaker, Kaggle Dataset→S3, local
  Airflow→MWAA, Compose→ECS, local→hosted MLflow. D-4 proves one leg of it.
- **D-12 · Public deployment forces two things.** TLS on the API, since Vercel is HTTPS-only and a
  browser blocks `fetch` to an HTTP origin, with CORS naming the origin rather than `*`. And auth
  plus rate limiting, since a public inference endpoint is a compute drain anyone can trigger.
  Cost: the host is a single point of failure for MLflow and the API.

---

# 3 · Milestones

Twelve weeks, five members. Sequencing, not allocation.

| Weeks | Block | Gate |
|---|---|---|
| **0** | Access requests, **before week 1** | MOSDAC registration submitted, AWS confirmed, Kaggle token, VPS provisioned |
| **1–2** | Scaffold, CI skeleton, event windows fixed, ingestion running | **Real frames on disk** |
| **3–4** | Calibration, validation, features, triplets, split, DVC stages (P1, P3) | `dvc repro` rebuilds the corpus |
| **5–6** | A1 trained, MLflow seam working, baselines measured, registry populated (P2) | **A1 promoted to `champion`** |
| **7–8** | FastAPI, batch + real-time, Dockerfiles, compose, frontend routes live (P5, P6) | `docker compose up` serves a real prediction |
| **9–10** | 7 DAGs, 4 workflows, Prometheus, Grafana, drift + retrain trigger (P4, P7, P8) | the SSIM gate blocks a bad checkpoint |
| **11** | `λ_advect` sweep, A2 attempt, SHAP, visual XAI, SageMaker (P9, P10) | whatever converges is recorded |
| **12** | Report, model card, lifecycle doc, runbook, demo (P11) | every unit maps to a working artifact |

- **Week 0 is not optional.** MOSDAC approval has a real lead time and gates the operational
  target sensor. Submit the day this plan is approved
- **GOES-19 unblocks everything**: NOAA's bucket needs no credentials, so the whole pipeline and
  A1 can be built and tested on GOES while MOSDAC is pending. Ingest order: GOES → Himawari →
  INSAT. Nothing waits on INSAT except INSAT-specific results
- **Data before models.** If ingestion slips, corpus size gives way before the pipeline does
- **A1 before everything downstream.** Registry, gate, serving, monitoring and XAI consume A1 only
- **The report accumulates**: each block writes its section on completion. Week 12 assembles
