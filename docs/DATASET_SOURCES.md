# Dataset sources

Access paths and calibration per sensor. Parameters in `params.yaml` under `data:`;
constants in `src/antara/config.py`. Windows and preprocessing are our own; every figure
below is measured.

| Sensor | Band | λ | Cadence | Nadir | Role |
|---|---|---|---|---|---|
| GOES-19 ABI | C13 | 10.35 µm | 10 min | 2 km | Supervision, no credentials |
| Himawari-9 AHI | B13 | 10.4 µm | 10 min | 2 km | Supervision, no credentials |
| INSAT-3DS | TIR1 | 10.8 µm | 30 min | 4 km | Operational target |
| INSAT-3DR | TIR1 | 10.8 µm | 30 min | 4 km | Midpoint validation only |

Supervision is free from the 10-min sensors: feed the outer two of three consecutive
frames, supervise against the middle.

## Data credits

- GOES-19 imagery comes from [NOAA via AWS Open Data](https://registry.opendata.aws/noaa-goes/).
- Himawari-9 imagery comes from the [Japan Meteorological Agency via NOAA on AWS](https://registry.opendata.aws/noaa-himawari/).
- INSAT-3DS and INSAT-3DR observations use the Level 1B full-disk products
  `3SIMG_L1B_STD` and `3RIMG_L1B_STD`. Data Source MOSDAC/SAC/ISRO. https://mosdac.gov.in

See the [MOSDAC data guidelines](https://www.mosdac.gov.in/look/DOCS/mosdac-data-guidelines_english.pdf)
for citation requirements and the distinction between downloaded and value-added products.
Use the associated product DOI when citing MOSDAC data.

## GOES-19

[Registry](https://registry.opendata.aws/noaa-goes/) · [bucket browser](https://noaa-goes19.s3.amazonaws.com/index.html)

- **Key** `s3://noaa-goes19/ABI-L1b-RadF/<year>/<doy>/<hour>/OR_ABI-L1b-RadF-M6C13_G19_s*.nc`
- Day-of-year, so iterate ordinal dates; a month-boundary window stays contiguous
- Anonymous S3 (`botocore.UNSIGNED`), no credentials
- **Put the channel in the prefix**, not a post-filter. Listings are channel-sorted and an
  hour holds ~96 objects across 16 bands, so a paged `list_objects_v2` returns only C01/C02
  and C13 looks absent
- **≈26 MB/frame** full disk, 6 frames/hour → **≈3.7 GB/day** (measured 2026-06-15)
- **Calibration** variable `Rad`, inverted with the file's own coefficients
  ([PUG vol. 3](https://www.goes-r.gov/users/docs/PUG-L1b-vol3.pdf)):

  ```
  BT = (planck_fk2 / ln(planck_fk1 / Rad + 1) - planck_bc1) / planck_bc2
  ```

  Floor `Rad` at a small positive value first, or the log diverges. The coefficients are per-band
  and revisable upstream, so they come from the granule. `ABI-L2-CMIP*` carries `CMI` already in
  Kelvin, but L1b is the primary source, so the inversion is required
- **Licence** US Government work, public domain

## Himawari-9

[Registry](https://registry.opendata.aws/noaa-himawari/)

- **Key** `s3://noaa-himawari9/AHI-L1b-FLDK/<year>/<month>/<day>/<HHMM>/`
  matching `HS_H09_<date>_<HHMM>_B13_FLDK_R20_S<nn>10.DAT.bz2`
- Anonymous S3. Prefer this over [JAXA P-Tree](https://www.eorc.jaxa.jp/ptree/), which needs registration
- **A full disk is 10 segments**, suffixed `S0110`…`S1010` (segment-of-total, not a sequence
  number). Fewer than 10 present means an incomplete scan, which is skipped rather than partially
  reassembled
- **≈24 MB/scan** compressed across all 10 segments, ≈6 MB per segment decompressed
  (measured 2026-06-15)
- **Read** decompress each `.bz2`, then `satpy.Scene(reader="ahi_hsd", filenames=[...])`.
  Satpy handles reassembly and calibration; output is already Kelvin
- **Attribution** Credit JMA for the Himawari-9 observations and cite the AWS registry entry.

## INSAT-3DS and INSAT-3DR

[MOSDAC](https://www.mosdac.gov.in/) · [catalog](https://www.mosdac.gov.in/catalog/satellite.php) · official client [`mdapi.zip`](https://www.mosdac.gov.in/software/mdapi.zip)

- **Registration needs manual approval with a real lead time**: submit early.
  Credentials live in `.env`, outside image layers and logs
- **Auth** token API, not basic auth:

  | Call | Auth | Purpose |
  |---|---|---|
  | `GET /apios/datasets.json?datasetId=` | **none** | OpenSearch catalog |
  | `POST /download_api/gettoken` | user/pass JSON | Keycloak access + refresh token |
  | `POST /download_api/refresh-token` | refresh token | renew |
  | `GET /download_api/download?id=<metaid>` | `Bearer <access_token>` | granule bytes |

  Download is a **GET with `id` as a query param**; a POST returns 405. The token response is
  Keycloak-shaped (`access_token`, `expires_in`, `refresh_token`, `scope`), so honour
  `expires_in` and refresh rather than re-authenticating per granule.
  **The catalog needs no auth**, so window availability is verifiable before approval arrives;
  only the bytes need a token. Handle 503 (maintenance) separately from 401, or a maintenance
  window looks like an auth failure
- **Catalog response** `entries[]` with `identifier` (filename), `id` (the metaid used for
  download), `dcDate` as a `start/end` interval, and `enclosureLink` → `/uops/?metaid=`, which
  serves an SPA shell, not the file. `totalResults` against `itemsPerPage: 100` means paging is
  required. **A `date` param is ignored**: the response is newest-first regardless, so filter
  client-side on `dcDate` or page until the window is reached
- **Dataset ids** `3SIMG_L1B_STD` (3DS), `3RIMG_L1B_STD` (3DR).
  Filenames `3SIMG_18JUN2026_0000_L1B_STD_V01R00.h5`, `%d%b%Y_%H%M` in the stem
- **≈479 MB/granule** (all 6 imager channels), ~18× a single GOES band. At 30 min that is
  ≈23 GB/day, the binding storage constraint. TIR1 is extracted and the granule discarded; raw is
  not archived
- **Read** `IMG_TIR1` is `(1, 2816, 2805)` `uint16`, so take `[0]`. Datasets sit at the file
  root in `V01R00`; older products nest them under `L1B_Product`, so probe both
- **Calibration** counts → BT via `IMG_TIR1_TEMP`, a 1024-entry `float32` lookup table
  **carried inside the granule**, indexed by the clipped counts:

  ```python
  bt = lut[np.clip(counts, 0, len(lut) - 1)]
  ```

  Calibration is reproducible per file and needs no external doc version. Measured on
  `3SIMG_12SEP2026_0500`: LUT spans 180–340 K, counts 314–1023, BT 180.0–320.3 K
- **Licence** licensed, attribution required, **redistribution restricted**, which keeps the DVC
  remote from becoming an unauthorized mirror
- **If approval slips** GOES and Himawari carry on, with the INSAT gap stated as a limitation

## Gap-duration shift

Three consecutive 10-min frames give a **20-min** gap; INSAT's task is **30 min**. A
displacement shift, not just a sensor change. Mitigations, measured not assumed:
`triplets.gap_strides_min: [20, 40, 60]`, `triplets.condition_on_gap: true`, and A2's
continuous `t`. **Metrics are reported per gap duration**, since an aggregate hides it.

## What limits the date range

| Constraint | Date | Verified |
|---|---|---|
| Earliest `ABI-L1b-RadF` in `noaa-goes19` | **2024-10-11** (doy 285) | listing returns 96 objects/hour at doy 285, zero at 284 |
| GOES-19 operational as GOES-East | 2025-04-04 | pre-operational data exists but is post-launch testing |
| INSAT-3DS routine L1B distribution | 2024-04-01 | first light 2024-03-07 |
| MOSDAC catalog depth | ≥ 42,000 granules | paging reaches 2025 windows |

**The binding constraint is GOES-19 at 2024-10-11.** Any window needing all three sensors must
start after it. Windows before 2025-04-04 use pre-operational GOES data: usable for
supervision, with the caveat recorded.

## Candidate windows

Availability checked against the live sources; INSAT counts are granules in one UTC day
against 48 expected.

| Regime | Window | GOES | Himawari | INSAT |
|---|---|---|---|---|
| Pre-monsoon convection, N India | 2026-04-18 → 04-22 | ✓ | ✓ | 43/48 |
| Severe convection, E India | 2026-05-12 → 05-16 | ✓ | ✓ | 48/48 |
| Cyclone Ditwah, Bay of Bengal | 2025-11-26 → 12-03 | ✓ | **none** | 48/48 |
| Fair weather | any clear period after 2024-10-11 | - | - | - |

`noaa-himawari9` has no objects for 2025-11-26 (verified: the scan-slot prefix returns zero
keys), so the Ditwah window is GOES-only and the cross-sensor comparison cannot use it.

Regime sources: IMD All India Weather Summary for the convective outbreaks; IMD RSMC New Delhi
and [IBTrACS](https://www.ncei.noaa.gov/products/international-best-track-archive) for Ditwah.

**Ditwah is the only named NIO cyclone in range.** It peaked at Cyclonic Storm, not intense,
but it is the strongest system inside the INSAT-3DS operational period, and 2026 through August
produced only depressions. Take it or accept a weaker cyclone case.

The 2026-04-18 window is 5 INSAT granules short of a full day. Those gaps break three triplets
each, so the effective loss is larger than the frame count suggests; `antara eda` reports it.

## How much to pull

Measured, float16 compressed to ~0.36 of raw bytes:

| Sensor | Grid | Frames/day | Raw/day | Stored/day | Stored, 512² ROI |
|---|---|---|---|---|---|
| GOES-19 | 5424² | 144 | 3.7 GB | 3.0 GB | 27 MB |
| Himawari-9 | 5500² | 144 | 3.5 GB | 3.1 GB | 27 MB |
| INSAT-3DS | 2816×2805 | 48 | 23 GB | 0.27 GB | 9 MB |

Raw is transient, since each granule is deleted after extraction. Stored is what accumulates, and
`ingest.min_free_gb` and `ingest.max_stored_gb` bound it.

**Full disk: three windows × 2 days × three sensors ≈ 38 GB. ROI-cropped at 512²: 0.4 GB.**

That gap is the decision that matters. Full disk keeps the option of re-cropping and is the only way
to serve full-frame inference; cropped fits anywhere and trains identically, since training consumes
256² crops regardless. Cropping at ingest needs a re-download to undo.

Start with one day of GOES over one window, confirm the triplet yield with `antara eda`, then widen.

## Download concurrency

Measured on one host, 3 granules per sensor:

| Stage | Serial | Concurrent | Knob |
|---|---|---|---|
| GOES list, 1 day | 7.5 s | 1.6 s | `ingest.list_workers` |
| Himawari list, 1 day | 48 s | 6 s | `ingest.list_workers` |
| Himawari fetch, 1 scan | 17 s | 7.6 s | `ingest.segment_workers` |
| GOES ingest, 3 granules | 84 s | 49 s | `ingest.fetch_ahead` |
| Himawari ingest, 3 granules | 103 s | 47 s | all three |

`fetch_ahead` also bounds peak disk, since it caps how many raw granules exist at once. INSAT
granules are 479 MB, so raising it past 2 costs real space.

INSAT listing stays sequential: the catalog returns newest-first and ignores a date parameter, so
each page decides whether to keep paging.

## Splits

Chronological at whole window boundaries: consecutive frames are minutes apart, so a
random split leaks and inflates SSIM. Asserted in a test.

## Storage

`GOES-19 → Himawari-9 → INSAT-3DS`. Bulk bytes in a private Kaggle Dataset; DVC holds pipeline
definition and lineage. Only `tests/fixtures/` in git, 3 triplets under 5 MB, so CI has
deterministic input without a DVC pull.

`antara publish` pushes each sensor to its own slug, `<owner>/antara-<sensor>-frames`, and
`sync --publish` runs it automatically on Kaggle. A push to a new slug creates; a push to an
existing one adds a version, so the corpus stays one dataset per sensor.

Two API quirks worth knowing: `--keep-tabular` is mandatory or Kaggle rewrites `index.csv`, and a
version re-uploads the whole payload rather than a delta, which is why the corpus is sharded per
sensor.

Version notes carry the frame count, coverage, triplet yield, stored size and git SHA, so a dataset
version traces back to the code that produced it.

## Validation on ingest

Pandera contracts, before the feature stage:

| Check | Bound | Source |
|---|---|---|
| BT range | 150–350 K | `calibrate.bt_valid_*` · `BT_PHYSICAL_*_K` |
| NaN scanlines | none | decode fault, not weather |
| Grid shape | per sensor | a change means a product change |
| Cadence spacing | within tolerance | `data.cadence_tolerance_min` |

Failures are quarantined with the reason recorded rather than dropped: a silently shrinking corpus
looks identical to a working one.
