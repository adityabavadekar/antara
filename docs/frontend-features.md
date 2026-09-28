# Frontend

A platform for operating and inspecting the interpolation product. Six routes. Visual language is
`design.md §3`; structure follows [`satnaing/shadcn-admin`](https://github.com/satnaing/shadcn-admin),
covered in `design.md §3`.

Each route earns its place by showing something the operator tools cannot. MLflow's run
browser, Airflow's DAG list and Grafana's time series are linked to rather than rebuilt, and
summarised where a summary belongs on a dashboard.

```
Overview · Corpus · Inference · Timeline · Evaluation · Model
```

## Shell

Sidebar navigation, as in `shadcn-admin`: brand, the six routes, and the high-contrast and theme toggles at its foot. Beside it, a notice line pinned at the top carries live pipeline status, then the page, then a footer with policy links, tool links and a provenance line. Below the `md` breakpoint the sidebar gives way to a horizontal route bar. Skip link first in DOM.

Routes that show a workspace use three columns (controls left, subject centre, measurements right)
with either rail collapsible. View state lives in the URL, so any view is shareable.

## Overview

The landing page, and the only place the whole system is visible at once.

**Model in production**: name, alias, version, when it was promoted, headline SSIM, and a
per-sensor scorecard. If a challenger is waiting on approval, it says so.

**Pipeline**: last run and next scheduled per DAG, with failures surfaced rather than buried.
Corpus size, frames per sensor, when ingestion last succeeded.

**Health**: request rate, p99 latency, error rate, drift status, shadow SSIM trend. Summary
only; Grafana holds the detail and is linked.

**Recent activity**: promotions, ingest runs, retrain triggers, validation failures, newest
first.

**Quick actions**: run an interpolation, open the latest densified sequence.

## Corpus

The data we have, which no operator tool knows about.

Per-sensor inventory: frames, event windows, date coverage, total size, DVC version. Coverage
over time, so gaps are visible rather than discovered during training.

Validation status per window, with quarantined granules and their reasons. BT distribution per
sensor, against the reference distribution used for drift.

Triplet counts per gap duration and per split, since that ratio is what the domain-shift
analysis rests on.

## Inference

Upload a frame pair (T₀, T₂, and optionally the true midpoint) as `.nc`, `.h5` or `.npz`.
Drag and drop, with a metadata preview before anything runs. Or fetch a window by sensor, start
time and duration.

Four comparison modes: side by side, swipe, against ground truth, and error map. The two
ground-truth modes gate on truth being loaded and say why when unavailable.

A motion vector overlay toggles independently. Frame view or geographic projection. Fullscreen.
Zoom, pan, reset.

Per-frame scores appear alongside: SSIM, PSNR, MSE, MAE, FSIM, cloud Dice, flow consistency,
centroid shift. Export the result as `.nc`.

Recent sessions reload with one click.

## Timeline

The densified sequence, which is the actual product.

A tick rail with one mark per frame. Original and synthesized frames are distinguishable by
shape, by text label, and by colour, all three, so it reads in greyscale. Selecting a
synthesized frame marks the two originals it came from, so provenance is visible on the rail.

Transport: step, play/pause, speed. Cadence toggle for 30 / 15 / 7.5 min. Keyboard shortcuts
with hints visible. Canonical UTC large, viewer-local time small beneath it.

Export the sequence as an animation or as `.nc`.

## Evaluation

How good it is, and where it fails: the fairness view rather than a metrics dump.

Per-sensor and per-regime breakdown, because an aggregate hides subgroup performance
(`design.md §4`). Per gap duration, because training on 10-minute sensors and applying to
30-minute INSAT is a real shift.

Our model against the baselines (frame repetition, linear blend, classical flow, published
zero-shot models) as one comparison table.

Error maps, SSIM heatmaps, flow overlays, divergence fields, and the power spectrum against
ground truth. SHAP attribution over scene statistics, answering when the model can be trusted.

Export as a PDF report. Its conclusion states what the numbers show; missing figures are marked
missing.

## Model

Governance, not a run browser.

The model card: intended and out-of-scope use, data composition, per-sensor and per-regime
metrics, known failure modes, the promotion floor.

Promotion history: which checkpoint served when, which run produced it, who approved it, and
the gate result at the time. Lineage from any figure back to a data version and a code SHA.

Links out to the MLflow run and the DVC revision rather than reproducing them.

## Everywhere

Every value carries a quality status shown as **icon, text and colour together**, not colour
alone.

Long actions show real progress. An empty state names what is missing and the action that
resolves it. A disabled control says why. When something fails, the control that fixes it is
highlighted.

## Accessibility (WCAG 2.1 AA, also Unit V)

Keyboard-operable throughout, including timeline navigation. Every control has an accessible
name; every input has a label. Visible focus rings. Dialogs trap focus, close on Escape, and
restore focus on exit. Status changes are announced. Data images describe what is shown and
when, with the numbers also available as text. No text below 12px. Contrast verified against
the light palette. Layout survives 200% zoom. Animation respects `prefers-reduced-motion`.

## Not built

Undo · multi-user sessions · offline mode · server-side rendering of the viewport · a run
browser, DAG list or time-series explorer duplicating MLflow, Airflow or Grafana · 3D as a
primary view.
