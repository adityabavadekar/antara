"""Publish the frame corpus to a private Kaggle Dataset.

`/kaggle/working` is wiped at session end, so an unpublished run is lost.

One slug per sensor: a Kaggle version re-uploads the whole payload, not a delta, so
sharding keeps a push proportional to the sensor that changed. The slug stays stable and the
version increments, since `dataset_version` is the lineage field MLflow runs record.

The CLI is a subprocess, not an import: the `kaggle` package authenticates at import time and
would fail collection anywhere without credentials.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from antara.data.types import STORE_SUFFIX

log = logging.getLogger(__name__)

LICENSE = "other"

# Platform facts a consumer cannot derive from the frames. Sub-satellite longitude is why two
# sensors of equal nominal resolution are not interchangeable.
SENSORS = {
    "goes19": {
        "platform": "GOES-19 (GOES-East)",
        "instrument": "ABI, Advanced Baseline Imager",
        "product": "ABI-L1b-RadF (full disk radiances)",
        "subsatellite_lon": -75.0,
        "grid": "5424 x 5424, 2 km at nadir",
        "operator": "NOAA / NASA",
        "source": "s3://noaa-goes19 (anonymous)",
        "calibration": (
            "Radiance to brightness temperature by inverting the Planck function with the "
            "granule's own `planck_fk1/fk2/bc1/bc2` coefficients. Never hardcoded: they are "
            "per-band and revisable upstream."
        ),
    },
    "himawari9": {
        "platform": "Himawari-9",
        "instrument": "AHI, Advanced Himawari Imager",
        "product": "AHI-L1b-FLDK (full disk, 10 HSD segments)",
        "subsatellite_lon": 140.7,
        "grid": "5500 x 5500, 2 km at nadir",
        "operator": "JMA, redistributed by NOAA",
        "source": "s3://noaa-himawari9 (anonymous)",
        "calibration": (
            "Ten bz2 segments decompressed and reassembled with Satpy's `ahi_hsd` reader, which "
            "returns brightness temperature directly. A scan with fewer than ten segments is "
            "skipped rather than partially reassembled."
        ),
    },
    "insat3ds": {
        "platform": "INSAT-3DS",
        "instrument": "Imager, TIR1",
        "product": "3SIMG_L1B_STD",
        "subsatellite_lon": 82.0,
        "grid": "2816 x 2805, 4 km at nadir",
        "operator": "ISRO / MOSDAC",
        "source": "MOSDAC (authenticated)",
        "calibration": (
            "Counts to brightness temperature through `IMG_TIR1_TEMP`, a 1024-entry lookup table "
            "carried inside each granule, indexed by the clipped counts. Reproducible per file, "
            "with no external table version to track."
        ),
    },
    "insat3dr": {
        "platform": "INSAT-3DR",
        "instrument": "Imager, TIR1",
        "product": "3RIMG_L1B_STD",
        "subsatellite_lon": 74.0,
        "grid": "2816 x 2805, 4 km at nadir",
        "operator": "ISRO / MOSDAC",
        "source": "MOSDAC (authenticated)",
        "calibration": (
            "Counts to brightness temperature through `IMG_TIR1_TEMP`, a 1024-entry lookup table "
            "carried inside each granule, indexed by the clipped counts. Reproducible per file, "
            "with no external table version to track."
        ),
    },
}

COLUMNS = [
    ("sensor", "which sensor produced the frame"),
    ("timestamp", "scan start, ISO-8601 UTC"),
    ("path", "the frame filename in this dataset"),
    ("shape", "grid, `rows x cols`"),
    ("bt_min / bt_max / bt_mean / bt_std", "brightness temperature statistics, kelvin, NaN-aware"),
    ("nan_fraction", "share of the grid that is off-disk or undecodable"),
    ("cloud_fraction_240k", "share of valid pixels below 240 K, deep convection"),
    ("cloud_fraction_260k", "share of valid pixels below 260 K, general cloud"),
    ("source_bytes / stored_bytes", "source granule size and stored size"),
    ("stored_dtype", "`float16`"),
    ("window", "event window label, the split boundary"),
    ("geo_bounds", "`[west, south, east, north]` in degrees"),
    ("attrs", "projection and instrument metadata as JSON"),
]


@dataclass(frozen=True)
class PublishResult:
    slug: str
    action: str
    files: int
    bytes: int
    version_notes: str

    def line(self) -> str:
        return f"{self.slug}: {self.action} · {self.files} files · {self.bytes / 1e9:.2f} GB"


def _kaggle() -> list[str]:
    """The Kaggle CLI: the venv's own first, then PATH, then uv's tool cache."""
    for candidate in (Path(sys.executable).parent / "kaggle", shutil.which("kaggle")):
        if candidate and Path(candidate).exists():
            return [str(candidate)]
    if shutil.which("uv"):
        return ["uv", "tool", "run", "kaggle"]
    raise RuntimeError("no kaggle CLI: install it with `uv sync --extra orchestrate`")


def credentials_present() -> bool:
    """Whether the CLI can authenticate, asked by calling it.

    A Kaggle kernel has no `KAGGLE_USERNAME`/`KAGGLE_KEY` and no `~/.kaggle/`, yet its CLI is
    already authorized, so inferring from the environment refused to publish on a kernel that
    could.
    """
    code, _ = run(["config", "view"], timeout=120)
    return code == 0


def run(args: list[str], timeout: int = 3600) -> tuple[int, str]:
    cmd = [*_kaggle(), *args]
    log.info("$ %s", " ".join(cmd))
    p = subprocess.run(
        cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout
    )
    return p.returncode, p.stdout.strip()


def cli_username() -> str | None:
    """The authenticated account, from `kaggle config view`."""
    code, out = run(["config", "view"], timeout=120)
    if code != 0:
        return None
    for line in out.splitlines():
        if "username" in line:
            return line.split(":")[-1].strip() or None
    return None


def owned() -> set[str]:
    """Slugs the authenticated user owns.

    `datasets status` cannot answer this: it returns 403 for a dataset that is absent and for
    one that belongs to someone else, so "missing" and "forbidden" are indistinguishable. A
    CSV listing is unambiguous, and a failure here raises rather than reading as "absent":
    creating over an existing slug fails, and the real error would be buried.
    """
    code, out = run(["datasets", "list", "--mine", "-v"], timeout=300)
    if code != 0:
        raise RuntimeError(f"cannot list datasets: {out}")
    rows = csv.reader(io.StringIO(out))
    next(rows, None)
    return {r[0] for r in rows if r}


def write_metadata(path: Path, slug: str, title: str, description: str = "") -> Path:
    """`dataset-metadata.json`, which the CLI requires beside the payload."""
    meta: dict[str, object] = {"title": title, "id": slug, "licenses": [{"name": LICENSE}]}
    if description:
        meta["description"] = description
    dst = path / "dataset-metadata.json"
    dst.write_text(json.dumps(meta, indent=2) + "\n")
    return dst


def write_manifest(path: Path, payload: dict) -> Path:
    """Provenance a training run parses, instead of the version notes."""
    dst = path / "antara-manifest.json"
    dst.write_text(json.dumps(payload, indent=2, default=str) + "\n")
    return dst


def write_readme(path: Path, text: str) -> Path:
    dst = path / "README.md"
    dst.write_text(text)
    return dst


def publish(
    frames_dir: Path,
    slug: str,
    title: str,
    notes: str,
    keep_versions: bool = True,
    quiet: bool = False,
    readme: str = "",
    manifest: dict | None = None,
    description: str = "",
    staging: Path | None = None,
    subdir: str = "frames",
) -> PublishResult:
    """Create the dataset, or add a version to it if the slug already exists.

    `--keep-tabular` is mandatory: without it Kaggle converts `index.csv` to its own CSV
    dialect, and the index is the corpus's source of truth.
    """
    if not frames_dir.is_dir():
        raise FileNotFoundError(frames_dir)
    if not any(p.suffix == STORE_SUFFIX for p in frames_dir.iterdir() if p.is_file()):
        raise ValueError(f"{frames_dir} holds no frames to publish")

    upload = stage(frames_dir, staging or frames_dir.parent / f".publish-{frames_dir.name}", subdir)

    write_metadata(upload, slug, title, description)
    if readme:
        write_readme(upload, readme)
    if manifest:
        write_manifest(upload, manifest)

    payload = [p for p in upload.rglob("*") if p.is_file() and p.name != "dataset-metadata.json"]
    total = sum(p.stat().st_size for p in payload)

    # `--dir-mode tar`, not zip: zip flattens, and the frames must arrive under `frames/`.
    args = ["-p", str(upload), "--keep-tabular", "--dir-mode", "tar"]
    if quiet:
        args.append("--quiet")

    if slug in owned():
        action = "version"
        cmd = ["datasets", "version", "-m", notes, *args]
        if not keep_versions:
            cmd.append("--delete-old-versions")
    else:
        action = "create"
        cmd = ["datasets", "create", *args]

    code, out = run(cmd)
    if code != 0:
        raise RuntimeError(f"kaggle {action} failed for {slug}: {out}")
    log.info("%s", out)
    return PublishResult(slug, action, len(payload), total, notes)


def stage(frames_dir: Path, staging: Path, subdir: str = "frames") -> Path:
    """Lay the payload out as `frames/*` plus root metadata.

    Hardlinks, so restructuring a multi-GB corpus costs nothing and the ingest tree is
    untouched. The folder keeps the metadata from being buried among hundreds of frame rows.
    """
    if staging.exists():
        shutil.rmtree(staging)
    (staging / subdir).mkdir(parents=True)

    for f in sorted(frames_dir.glob(f"*{STORE_SUFFIX}")):
        try:
            (staging / subdir / f.name).hardlink_to(f)
        except OSError:
            shutil.copy2(f, staging / subdir / f.name)
    for name in ("index.csv",):
        if (src := frames_dir / name).is_file():
            shutil.copy2(src, staging / name)
    return staging


def dataset_card(sensor: str, stats: dict, rows: list[dict], cfg: dict, lineage: dict) -> str:
    """README for the published dataset, generated from the index on every push."""
    import json as _json
    from collections import Counter

    info = SENSORS.get(sensor, {})
    cadence = cfg.get("cadence_min", "?")
    band = cfg.get("band", "?")
    subdir = cfg.get("subdir", "frames")

    windows = (
        "\n".join(
            f"| `{w}` | {n} | {cfg.get('regimes', {}).get(w, '-')} |"
            for w, n in stats["windows"].most_common()
        )
        or "| - | - | - |"
    )

    per_day = Counter(r["timestamp"].date() for r in rows)
    days = "\n".join(f"| {d} | {n} |" for d, n in sorted(per_day.items()))

    columns = "\n".join(f"| `{c}` | {d} |" for c, d in COLUMNS)

    bounds = "not recorded"
    if rows and rows[-1].get("geo_bounds"):
        try:
            w, s_, e, n = _json.loads(rows[-1]["geo_bounds"])
            bounds = (
                f"{abs(s_):.1f}°{'S' if s_ < 0 else 'N'} to {abs(n):.1f}°{'S' if n < 0 else 'N'}, "
                f"{abs(w):.1f}°{'W' if w < 0 else 'E'} to {abs(e):.1f}°{'W' if e < 0 else 'E'}"
            )
        except (ValueError, TypeError):
            pass

    return f"""# {info.get("platform", sensor)} thermal-infrared frames, band {band}

Calibrated brightness-temperature frames for **temporal densification** of geostationary
thermal IR: given frames at T0 and T2, synthesise the frame at T1, raising effective cadence.
Produced by the [Antara](https://github.com/adityabavadekar/antara) MLOps pipeline.

Generated by `antara publish`. Every number below is computed from `index.csv` in this dataset,
so it cannot drift from the data it describes.

## What this is

| | |
|---|---|
| Platform | {info.get("platform", "?")} |
| Instrument | {info.get("instrument", "?")} |
| Channel | **{band}**, ~{cfg.get("wavelength_um", "10.4")} µm thermal infrared window |
| Native grid | {info.get("grid", "?")} |
| Sub-satellite longitude | {info.get("subsatellite_lon", "?")}° |
| Nominal cadence | {cadence} min |
| Upstream product | `{info.get("product", "?")}` |
| Operator | {info.get("operator", "?")} |
| Retrieved from | {info.get("source", "?")} |
| Spatial coverage | {bounds} |

The 10.4 µm window sees cloud-top temperature through clear air, which is why it is the channel
for convective tracking: colder means higher, and motion between frames is what a densification
model has to learn.

## This version

| | |
|---|---|
| Frames | **{stats["frames"]}** |
| Date range | {stats["first"]:%Y-%m-%d %H:%M} to {stats["last"]:%Y-%m-%d %H:%M} UTC |
| Days covered | {len(per_day)} |
| Usable triplets | **{stats["triplets"]}** |
| Completeness | {stats["completeness"] * 100:.1f}%, {stats["missing_frames"]} frames missing in {stats["gaps"]} gaps |
| Stored | {stats["stored_gb"]:.2f} GB, from {stats["source_gb"]:.2f} GB of source granules |
| Brightness temperature | {stats["bt_min"]:.1f} to {stats["bt_max"]:.1f} K, mean {stats["bt_mean"]:.1f} K |
| Off-disk (NaN) | {stats["nan_fraction"] * 100:.1f}% |
| Cloud cover | {stats["cloud_240k"] * 100:.1f}% below 240 K, {stats["cloud_260k"] * 100:.1f}% below 260 K |

Completeness is computed **per window and summed**, never across the whole index: the windows are
chosen months apart, so the span between them is not missing data.

### Frames per day

| Date (UTC) | Frames |
|---|---|
{days}

A day short of `1440 / {cadence}` frames was sampled rather than exhaustively pulled, so gaps here
are a collection choice, not upstream loss.

### Event windows

| Window | Frames | Regime |
|---|---|---|
{windows}

## Layout

```
{subdir}/                 the frames, one HDF5 each: raw arrays + calibration table
index.csv                 one row per frame, the source of truth
antara-manifest.json      machine-readable provenance
README.md                 this file
```

## Processing applied

Upstream granule to stored frame, in order:

1. **Retrieved** one granule at a time from {info.get("source", "the upstream archive")}.
2. **Calibrated.** {info.get("calibration", "See the upstream product guide.")}
3. **Characterised.** Per-frame statistics computed NaN-aware and written to `index.csv`:
   BT range and moments, off-disk fraction, and cloud fractions at 240 K and 260 K.
4. **Cast to `float16`** and saved in HDF5 (`.h5`) format with gzip compression and shuffle filter.
   At 180-330 K that is ~0.03 K resolution, below sensor noise, at half the bytes of `float32`.
5. **Indexed**, then the raw granule was **deleted**. Storage is bounded by design, so the
   projection metadata needed to locate pixels travels in the index rather than the granule.

Deliberately **not** done, so a consumer can choose: no reprojection or regridding, no
resampling to a common grid, no normalisation, no cropping, no gap filling or interpolation, no
cloud masking beyond the recorded fractions, and no radiometric correction beyond the standard
calibration above. Frames are on the sensor's native fixed grid.

## Reading a frame

```python
import h5py, pandas as pd

idx = pd.read_csv("index.csv", parse_dates=["timestamp"]).sort_values("timestamp")
with h5py.File("{subdir}/" + idx.path.iloc[0], "r") as f:
    bt = f["matrix"][:].astype("float32")   # kelvin, NaN off-disk
```

`index.csv` columns:

| Column | Meaning |
|---|---|
{columns}

`attrs` holds the projection: for a geostationary fixed grid that is the sweep axis, the
perspective point height, the ellipsoid, and the longitude of the projection origin. Combined
with the scan-angle extent it locates every pixel without the source granule.

## Building triplets

A triplet is three **consecutive** frames at nominal cadence: the outer two are the input, the
middle one is the target. Gaps cost more than they appear to, because one missing frame breaks
every window containing it, so it costs three triplets rather than one.

```python
d = idx.timestamp.diff().dt.total_seconds().div(60)
ok = (d.shift(-1).sub({cadence}).abs() <= 1) & (d.shift(-2).sub({cadence}).abs() <= 1)
triplets = [(i, i + 1, i + 2) for i in idx.index[ok]]
```

## Splitting

Split **chronologically at whole window boundaries**, using the `window` column. Consecutive
frames are minutes apart, so a random split puts near-identical images in train and test and
inflates SSIM into a meaningless number.

## Provenance

| | |
|---|---|
| Code commit | `{lineage.get("git_sha", "unknown")}` |
| Generated | {lineage.get("generated_at", "unknown")} |
| Environment | {lineage.get("environment", "unknown")} |

A `-dirty` suffix on the commit means the working tree had uncommitted changes, so the SHA alone
does not identify the code that produced these frames.

## Source and licence

{cfg.get("attribution") or "See the upstream provider's terms."}
"""
