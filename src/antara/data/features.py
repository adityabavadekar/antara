"""Repair, normalize, crop, pair: from indexed frames to a triplet manifest.

Geometry and tolerances come from `params.yaml`.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from antara.data.ingest import FrameMeta

log = logging.getLogger(__name__)

COARSE_SIDE = 640  # ROI scoring resolution
MIN_VALID_FRACTION = 0.75  # below this a crop is mostly off-disk
LUT_RAIL_TOLERANCE_K = 0.5  # INSAT pins at the LUT rails off-disk and at saturation


@dataclass(frozen=True)
class Triplet:
    sensor: str
    t0: Path
    t1: Path
    t2: Path
    gap_min: float
    timestamp: datetime
    window: str | None = None
    roi: tuple[int, int, int, int] | None = None


def repair(bt: np.ndarray, invalid: np.ndarray, kernel: int = 3) -> np.ndarray:
    """Fill invalid pixels from a median-filtered neighbourhood, seeded with the finite median.

    `invalid` must exclude off-disk space; only sensor dropouts are repaired.
    """
    if not invalid.any():
        return bt.astype("f4", copy=True)
    out = bt.astype("f4", copy=True)
    finite = out[np.isfinite(out) & ~invalid]
    out[invalid] = float(np.median(finite)) if finite.size else np.nan
    if finite.size:
        import cv2

        k = kernel if kernel % 2 else kernel + 1
        smoothed = cv2.medianBlur(out, k)
        out[invalid] = smoothed[invalid]
    return out


def valid_mask(bt: np.ndarray, sensor: str, vmin: float, vmax: float) -> np.ndarray:
    """Pixels carrying a real measurement.

    Sensor-specific: INSAT's off-disk sits at the LUT floor (180 K) and saturation at the
    ceiling, both finite, so finiteness alone accepts 27% fill.
    """
    ok = np.isfinite(bt) & (bt >= vmin) & (bt <= vmax)
    if sensor.startswith("insat"):
        finite = bt[np.isfinite(bt)]
        if finite.size:
            ok &= bt > finite.min() + LUT_RAIL_TOLERANCE_K
            ok &= bt < finite.max() - LUT_RAIL_TOLERANCE_K
    return ok


def normalize(bt: np.ndarray, band_min: float, band_max: float) -> np.ndarray:
    """Clip to the normalization band and scale to [0, 1]. Narrower than the physical bounds."""
    if band_max <= band_min:
        raise ValueError(f"band_max {band_max} must exceed band_min {band_min}")
    return ((np.clip(bt, band_min, band_max) - band_min) / (band_max - band_min)).astype("f4")


def denormalize(x: np.ndarray, band_min: float, band_max: float) -> np.ndarray:
    """Back to Kelvin. Metrics need physical units; MAE in [0,1] is unreadable."""
    return (x.astype("f4") * (band_max - band_min) + band_min).astype("f4")


def norm_band(rows: list[dict[str, object]], quantile: float = 0.999) -> tuple[float, float]:
    """Derive the normalization band from indexed frames rather than hardcoding it.

    A fixed 320 K ceiling clips real daytime signal on three of four sensors (332 K measured
    on GOES).
    """
    lo = [float(str(r["bt_min"])) for r in rows if r.get("bt_min") not in (None, "")]
    hi = [float(str(r["bt_max"])) for r in rows if r.get("bt_max") not in (None, "")]
    if not lo or not hi:
        raise ValueError("no bt_min/bt_max in the index rows")
    return (
        float(np.quantile(lo, 1.0 - quantile)),
        float(np.quantile(hi, quantile)),
    )


def choose_roi(
    frames: list[np.ndarray],
    crop_size: int,
    full_shape: tuple[int, int],
    sensor: str = "",
    vmin: float = 150.0,
    vmax: float = 350.0,
) -> tuple[int, int, int, int]:
    """Locate the most convectively active crop across a window.

    Scores coldness plus temporal variance, rejects mostly-off-disk regions, box-filters
    before argmax. Fixed per sensor and window, so every triplet shares a grid.

    Coldness is scored against the observed maximum, since a hardcoded ceiling means nothing
    on a sensor whose warm end sits elsewhere.
    """
    import cv2

    if not frames:
        raise ValueError("no frames to score")
    h, w = full_shape
    if crop_size > min(h, w):
        raise ValueError(f"crop {crop_size} exceeds frame {full_shape}")

    # Off-disk must be NaN before scoring, or empty space scores as the coldest region.
    masked = [np.where(valid_mask(f, sensor, vmin, vmax), f, np.nan) for f in frames]
    scale = min(COARSE_SIDE / max(masked[0].shape), 1.0)
    coarse = [
        cv2.resize(f, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1.0 else f
        for f in masked
    ]
    stack = np.stack(coarse).astype("f4")
    if not np.isfinite(stack).any():
        raise ValueError("no valid pixels to score after masking")
    warm = float(np.nanmax(stack))
    with np.errstate(invalid="ignore"):
        score = (warm - np.nanmean(stack, axis=0)) + 2.0 * np.nanstd(stack, axis=0)
    score = np.nan_to_num(score, nan=-1e9)
    valid = np.mean(np.isfinite(stack), axis=0)
    score[valid < MIN_VALID_FRACTION] = -1e9

    box = max(8, round(crop_size * coarse[0].shape[0] / h))
    summed = cv2.boxFilter(score, -1, (box, box), normalize=True, borderType=cv2.BORDER_ISOLATED)
    cy, cx = np.unravel_index(np.argmax(summed), summed.shape)
    top = round(cy * h / coarse[0].shape[0]) - crop_size // 2
    left = round(cx * w / coarse[0].shape[1]) - crop_size // 2
    top = max(0, min(top, h - crop_size))
    left = max(0, min(left, w - crop_size))
    return (top, left, crop_size, crop_size)


def build_triplets(
    frames: list[FrameMeta], gap_min: float, tolerance_min: float
) -> Iterator[Triplet]:
    """Pair consecutive frames matching `gap_min`.

    Both intervals are checked, so a missing frame breaks the triplet rather than
    silently widening the gap.

    One sensor only. Merging 3DS and 3DR puts 95.65% of adjacent pairs across satellites,
    mixing viewing geometry while the yield still looks healthy.
    """
    ordered = sorted(frames, key=lambda f: f.timestamp)
    sensors = {f.sensor for f in ordered}
    if len(sensors) > 1:
        raise ValueError(f"build_triplets needs one sensor, got {sorted(sensors)}")
    for a, b, c in zip(ordered, ordered[1:], ordered[2:], strict=False):
        g01 = (b.timestamp - a.timestamp).total_seconds() / 60.0
        g12 = (c.timestamp - b.timestamp).total_seconds() / 60.0
        if abs(g01 - gap_min) <= tolerance_min and abs(g12 - gap_min) <= tolerance_min:
            if a.window != c.window:
                continue
            yield Triplet(
                sensor=a.sensor,
                t0=Path(a.path),
                t1=Path(b.path),
                t2=Path(c.path),
                gap_min=round((g01 + g12) / 2.0, 3),
                timestamp=b.timestamp,
                window=a.window,
            )


def chronological_split(
    triplets: list[Triplet], ratios: dict[str, float]
) -> dict[str, list[Triplet]]:
    """Split at whole event-window boundaries.

    Never random: consecutive frames are near-identical, so a random split leaks.

    Split per sensor, then merge: a global split hands the test set to whichever sensor falls
    last in time, which is how a 54-Himawari / 3-INSAT test set happens.
    """
    need = {"train", "val", "test"}
    if not need <= set(ratios):
        raise ValueError(f"ratios must cover {sorted(need)}, got {sorted(ratios)}")
    out: dict[str, list[Triplet]] = {"train": [], "val": [], "test": []}
    by_sensor: dict[str, list[Triplet]] = {}
    for t in triplets:
        by_sensor.setdefault(t.sensor, []).append(t)

    for sensor, group in sorted(by_sensor.items()):
        # Whole windows: a window split down the middle leaks across the cut.
        windows: dict[str | None, list[Triplet]] = {}
        for t in sorted(group, key=lambda x: x.timestamp):
            windows.setdefault(t.window, []).append(t)
        keys = list(windows)
        if len(keys) >= 3:
            n = len(keys)
            n_train = max(1, round(n * ratios["train"]))
            n_val = max(1, round(n * ratios["val"]))
            n_train = min(n_train, n - 2)
            n_val = min(n_val, n - n_train - 1)
            bounds = {
                "train": keys[:n_train],
                "val": keys[n_train : n_train + n_val],
                "test": keys[n_train + n_val :],
            }
            for split, ks in bounds.items():
                for k in ks:
                    out[split].extend(windows[k])
        else:
            # Too few windows to split by window; fall back to a time cut inside the sensor.
            flat = sorted(group, key=lambda x: x.timestamp)
            n = len(flat)
            i = max(1, int(n * ratios["train"])) if n >= 3 else 1
            j = min(i + max(1, int(n * ratios["val"])), n - 1) if n >= 3 else min(2, n)
            out["train"].extend(flat[:i])
            out["val"].extend(flat[i:j])
            out["test"].extend(flat[j:])
        n_tr = sum(1 for t in out["train"] if t.sensor == sensor)
        n_va = sum(1 for t in out["val"] if t.sensor == sensor)
        n_te = sum(1 for t in out["test"] if t.sensor == sensor)
        if len(keys) < 6:
            # One window per split is the floor, so few windows cannot honour a ratio.
            log.warning(
                "%s has %d window(s): the split follows window boundaries, not the requested "
                "ratios (got %d/%d/%d triplets)",
                sensor,
                len(keys),
                n_tr,
                n_va,
                n_te,
            )
        log.info(
            "%s: %d triplets over %d window(s) -> train %d, val %d, test %d",
            sensor,
            len(group),
            len(keys),
            n_tr,
            n_va,
            n_te,
        )
    return out


def check_split(split: dict[str, list[Triplet]], min_test_per_sensor: int = 1) -> list[str]:
    """Problems that make a results table unciteable, returned rather than raised.

    A sensor with a handful of test triplets supports no claim about it, and overlapping
    splits invalidate every number.
    """
    problems = []
    sensors = {t.sensor for ts in split.values() for t in ts}
    for sensor in sorted(sensors):
        n = sum(1 for t in split["test"] if t.sensor == sensor)
        if n < min_test_per_sensor:
            problems.append(f"{sensor}: {n} test triplets, below the {min_test_per_sensor} floor")
    for a, b in (("train", "val"), ("train", "test"), ("val", "test")):
        shared = {t.t1 for t in split[a]} & {t.t1 for t in split[b]}
        if shared:
            problems.append(f"{a}/{b} share {len(shared)} target frame(s): leakage")
    return problems


def cache_frame(
    meta: FrameMeta,
    roi: tuple[int, int, int, int],
    cache_dir: Path,
    vmin: float = 150.0,
    vmax: float = 350.0,
    repair_kernel: int = 3,
) -> Path:
    """Write the repaired, cropped frame once. Every frame is touched once per epoch.

    Kelvin, not normalized, so the band can change without rebuilding. Returns an existing
    file untouched, making a rebuild resumable.
    """
    from antara.data.ingest import load_frame

    cache_dir.mkdir(parents=True, exist_ok=True)
    top, left, h, w = roi
    dst = cache_dir / f"{Path(meta.path).stem}_{top}_{left}_{h}x{w}.npy"
    if dst.exists():
        return dst
    bt = load_frame(Path(meta.path))[top : top + h, left : left + w]
    ok = valid_mask(bt, meta.sensor, vmin, vmax)
    out = repair(bt, ~ok & np.isfinite(bt), kernel=repair_kernel)
    tmp = dst.with_suffix(".part.npy")
    np.save(tmp, out.astype("f4"))
    tmp.rename(dst)
    return dst


def write_manifest(
    split: dict[str, list[Triplet]],
    dst: Path,
    code_sha: str | None = None,
    extra: dict[str, object] | None = None,
) -> Path:
    """Write the manifest with the git SHA, which carries lineage across Kaggle."""
    payload: dict[str, object] = {
        "created_utc": datetime.now(UTC).isoformat(),
        "code_sha": code_sha,
        "counts": {k: len(v) for k, v in split.items()},
        "per_sensor": {
            k: dict(sorted(Counter(t.sensor for t in v).items())) for k, v in split.items()
        },
        "problems": check_split(split),
        "splits": {
            k: [
                {
                    "sensor": t.sensor,
                    "timestamp": t.timestamp.isoformat(),
                    "gap_min": t.gap_min,
                    "window": t.window,
                    "roi": list(t.roi) if t.roi else None,
                    "t0": Path(t.t0).name,
                    "t1": Path(t.t1).name,
                    "t2": Path(t.t2).name,
                }
                for t in sorted(v, key=lambda x: (x.sensor, x.timestamp))
            ]
            for k, v in split.items()
        },
    }
    if extra:
        payload.update(extra)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".part")
    tmp.write_text(json.dumps(payload, indent=2, default=str))
    tmp.rename(dst)
    return dst
