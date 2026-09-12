# Design

---

# 1 · Structure

```
src/antara/
  config.py         settings, physical constants, params.yaml access
  cli.py            entrypoints called by DVC stages and Airflow tasks
  kaggle.py         push a Kaggle kernel, wait for it, verify the published dataset
  monitoring.py     drift (KS, PSI), Prometheus collectors
  explain.py        error maps, flow overlays, SHAP/LIME surrogate (planned)
  data/             ingest, goes, himawari, insat, s3, eda, publish, validate, features, types
  models/           blocks, a1_pyramid, a2_field, a3_advect, baselines (planned)
  training/         loop, losses, kaggle, registry (planned)
  evaluation/       metrics, report (planned)
  serving/          app; routes, schemas, inference, batch (planned)

scripts/          kaggle_sync.py, kernel/ : the source and kernel pushed to Kaggle
notebooks/        Kaggle drivers (thin) + exploration
airflow/dags/     ingest_daily, kaggle_ingest, preprocess, interpolate_batch, evaluate,
                  retrain, report
                  common.py holds defaults, assets and the CLI shim; no pipeline logic
docker/           api|train|airflow.Dockerfile, compose.yaml, prometheus, grafana (planned)
sagemaker/        cloud training job + endpoint (planned)
frontend/         Next.js platform, six routes (§3)
tests/            flat modules + fixtures/
params.yaml       shared contract: DVC stages, Airflow tasks, Kaggle launcher
dvc.yaml          stage definitions
```

Most of this does not exist yet. **Empty files are not committed ahead of their
implementation**: a module appears when it does something. The tree above is the agreement
about where things go when they arrive.

- **DVC and Airflow call the same CLI.** One implementation, two drivers
- Import paths are stable whether a subsystem is a module or a package (`antara.serving`), so
  either can become the other without touching callers
- `train.Dockerfile` is for local CPU smoke runs, not a compose service; GPU training is on
  Kaggle
- `tests/fixtures/` is the only committed binary data (3 triplets, <5 MB), so the CI gate has
  deterministic input without a DVC pull
- CI runs `dvc status` only; `dvc repro` needs data access and stays manual

**Conventions**: Python ≥3.11 with `uv`; `ruff` lint and format; `ty` for types; checks in CI
and via `task check`, not git hooks; Conventional Commits; branch per work item; `main`
protected (CI green + 1 review); module docstring states what it owns; comments explain *why*.

---

# 2 · Models

Own designs, from scratch. Published models are cited benchmarks only. **Forbidden:** freezing a
pretrained VFI network and training a residual head on top.

### A1 · Pyramidal flow + synthesis (primary)

```
shared encoder → 4-level feature pyramid
coarse → fine, per level:
    correlate T₀/T₂ features in a local window
    predict bidirectional flow residual, add to upsampled flow
warp T₀ forward, T₂ backward by half-flows
synthesis decoder: [warped pair, original pair, flows, occlusion logits] → T₁
```

~2–4M params, end-to-end, no pretrained weights. PS-12 asks for optical-flow-based, and
coarse-to-fine handles the displacement a 30-min gap produces. Most likely of the three to converge
on a small corpus. Ours to decide and record: correlation radius, pyramid depth, explicit vs
implicit occlusion, reconstruction-only vs plus smoothness.

### A2 · Continuous temporal field

```
encoder(T₀, T₂) → latent code z
decoder(z, t)   → frame at any t ∈ (0,1)
```

`t` enters via positional encoding. **Why it earns its place:** PS-12 wants 30 → 15 → 7.5, and a
midpoint model reaches 7.5 recursively, compounding its own error, this queries t = 0.25 directly.
Continuous `t` sampling also exposes it to varying displacement, addressing the gap-duration shift
A1 and A3 face. Risk: harder convergence, and low data punishes implicit representations. Research
arm; non-convergence is recorded as a negative result (D-7).

### A3 · Advection-regularized

A1 plus a physics residual on `∂T/∂t + (u · ∇)T ≈ 0`, weighted `λ_advect`. A legitimate inductive
bias for TIR cloud imagery, and a physical prior is what a small corpus needs. Gives the MLflow
sweep a clean interpretable axis: `λ_advect` from 0 (= A1) upward. **Report caveat:** advection is
an approximation, convective initiation creates and destroys cold cloud tops, violating it. Expect
optimal λ small but nonzero.

### Baselines

Frame repetition (absolute floor) · linear blend (naive floor) · Farnebäck and TV-L1 + warp
(classical, non-learned) · RIFE and IFRNet zero-shot from published checkpoints.

Classical flow baselines matter: PS-12 claims classical methods blur cloud fields, and measuring it
ourselves substantiates the problem statement instead of taking it on faith.

### Training

| Aspect | Plan |
|---|---|
| Supervision | withhold middle frame of three consecutive, predict, compare |
| Gap durations | mixed strides + gap as a conditioning input; 20-min train vs 30-min INSAT is a real shift, measured per duration |
| Samples | random 256² crops, multiple per frame |
| Augmentation | flips, rotations, intensity jitter within physical BT bounds |
| Split | chronological at event-window boundaries, 70/15/15, ≥1 window per sensor per split (D-5) |
| Loss | Charbonnier + census/gradient; A3 adds the advection residual |
| Promotion | SSIM on held-out; floor from our own first A1 run |
| Compute | Kaggle GPU (D-1), hosted MLflow (D-1a) |
| Order | **A1 by week 6 is the floor**; A3 is a sweep on top; A2 is a stretch (D-7) |

**Expected**: likely **below** RIFE/IFRNet zero-shot, which trained on large
natural-video corpora. Expect to comfortably beat linear blend and classical flow: *a learned model
on domain data beats non-learned domain-agnostic methods* is the meaningful claim. Every figure
`TBD` until a run produces it.

---

# 3 · Frontend

A platform for operating and inspecting the interpolation product, six routes enumerated in
[`frontend-features.md`](frontend-features.md). This section is the visual language only.

Target: a government scientific data portal (MOSDAC, Bhuvan). Institutional, dense, accessible.

**Light and dark, both first-class**, on `light | dark | system` with the choice persisted. Dark is
a desaturated slate ground keeping the same 1px-rule structure and no elevation; the accent carries
emphasis rather than brightness. Every token pair is verified at WCAG AA, and the high-contrast
toggle composes with either theme.

**Revises D-7a.** The original eight routes included thin re-implementations of MLflow, DVC and
Grafana views. Those are withdrawn; a route now earns its place by showing something the
operator tools cannot. Where a summary belongs on a dashboard it is summarised and linked, and
the detail stays in the tool that owns it:

| Concern | Evidence |
|---|---|
| Experiments, registry, promotion | MLflow UI |
| Data versioning, lineage | `dvc.lock` + `dvc dag` |
| Pipeline runs | Airflow UI |
| Latency, drift, rolling SSIM | Grafana |
| Serving contract | FastAPI `/docs` |

## Design language

- Light ground: `#ffffff` surface, `#f4f6f8` page, `#e2e6ea` rules
- ISRO deep blue `#0b3d6b` primary, saffron `#ff6b1a` accent (active state and alerts only),
  `#1a7f4b` success, `#b3261e` error, neutral greys elsewhere
- System sans; `tabular-nums` for every metric; monospace for timestamps, filenames, run IDs
- Sharp corners (2px max), 8px base spacing, compact rows. Structure from 1px rules and
  spacing, not elevation
- **Icons rather than emoji.** `lucide-react` throughout, because an emoji renders differently per
  platform and carries no accessible name
- **Flat, with one exception.** No shadows, gradients, glows or blurs. Transitions and
  transforms only on interactive affordances: scrubber, swipe divider, panel collapse,
  hover, focus. A comparison viewport without motion feedback is harder to operate; that is
  the whole justification, and decoration does not qualify. Enforced in `globals.css` as an
  opt-in utility, not left to review
- Every animation behind `prefers-reduced-motion`
- 2D Leaflet for the geographic view. A small non-interactive globe is permitted for sensor
  context, with a text alternative

**shadcn/ui**, retuned on the way in: its defaults are rounded modern-SaaS with elevation on
every surface, so set the radius and colour tokens *before* installing components. Needed:
`dialog`, `tabs`, `select`, `slider`, `tooltip`, `dropdown-menu`, `badge`, `separator`,
`scroll-area`, `resizable`.

**Reference for structure:** [`satnaing/shadcn-admin`](https://github.com/satnaing/shadcn-admin).
Take its file organisation: one directory per route under `features/`, each with its own
`components/`; shared chrome in `components/layout/`; sidebar nav driven by a config file. Also
worth copying: a `skip-to-main` component, `long-text` for truncation with the full value on
hover, `confirm-dialog` as one reusable primitive, and a command palette.

Its visual language stays behind: dark modern-SaaS with rounded cards and elevation is what §3
exists to avoid. Its stack is Vite plus TanStack Router; ours is Next App Router, so routes are
directories rather than a generated route tree.

# 4 · Responsible AI (Unit V)

Image-to-image projects go vague here because SHAP/LIME and fairness metrics assume tabular
classification. Concrete answers:

### Bias and fairness

Protected attributes do not apply here; **sensor and regime disparity does**, and it is the right
analogue.

- **Per-sensor SSIM** for GOES-19, Himawari-9, INSAT-3DS. Expect INSAT worst: 30-min cadence means
  ~3× the displacement of a 10-min sensor, and its input arrives as quantized counts
- **Representation imbalance**: INSAT yields the fewest frames per window yet is the operational
  target, so an aggregate is dominated by high-cadence sensors: the "aggregate hides subgroup
  performance" failure that fairness analysis exists to catch, with sensors standing in for groups
- **Regime disparity**: score fair weather vs cyclone vs severe convection separately. Expect
  worst on rapid convective initiation, the case that matters most operationally. A model best at
  the easy regime and worst at the urgent one is a fairness problem in the operational sense
- **Mitigation and limits**: sensor-balanced sampling or loss weighting; report whether the gap
  closed. A small test subset carries little statistical power, and the figure is reported as such

All figures `TBD`.

### Explainability: both

**Tabular surrogate** (satisfies practical 9 literally): per-triplet features → predict that
triplet's SSIM, then SHAP globally and LIME on failures. Features: cloud fraction · mean/std/range
of BT · mean flow magnitude · flow divergence · `‖T₂ − T₀‖` · source sensor · cadence gap · hour of
day · high-frequency energy. Yields *quality degrades primarily with X, not Y*, i.e. **when the
model can be trusted**, and doubles as a pre-flight confidence estimate. **Limitation:** it
explains a surrogate of behaviour, not the network's internals.

**Visual XAI**: error map in Kelvin · SSIM heatmap · flow overlay · divergence field · power
spectrum pred vs GT (quantifies the blur PS-12 complains about) · 5-panel T₀/pred/GT/error/flow.
Together these answer "why should I believe this frame?" for a meteorologist.

### Privacy

Cloud-top imagery carries no personal data, so this section stays short. **Credential hygiene**: `MOSDAC_*` are real ISRO credentials, kept in `.env`, outside image layers and logs;
**licensing**: NOAA GOES is public domain, MOSDAC INSAT is licensed and requires attribution, so
the DVC remote stays off the redistribution path; **dual use**: one paragraph.

### Governance

- **Model card**: intended and out-of-scope use, data composition, per-sensor and per-regime
  metrics, failure modes (rapid convective initiation, night-time low contrast, sensor
  changeover), the SSIM promotion floor
- **Registry as audit trail**: which checkpoint served production when, and which run produced it
- **Promotion policy as code**: the SSIM gate in `promote-model.yaml`, not convention
- **Lineage**: `dvc.lock` + MLflow run IDs trace any report figure to exact data and code
- **Accessibility as governance**: a government-facing scientific tool that excludes users is not
  responsibly deployed
- **Known limits**: a small corpus and from-scratch training bound accuracy
