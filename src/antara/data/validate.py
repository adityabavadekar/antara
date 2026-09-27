"""Data contracts, run before `features`. Bounds come from `params.yaml`."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    reason: str | None = None


def check_bt_range(bt: np.ndarray, vmin: float, vmax: float) -> CheckResult:
    """Physical plausibility. Outside these is a decode or calibration fault."""
    values = np.asarray(bt, dtype=np.float64)
    finite = values[np.isfinite(values)]
    if finite.size == 0:
        return CheckResult(False, "no finite pixels")
    lo, hi = float(finite.min()), float(finite.max())
    if lo < vmin or hi > vmax:
        bad = int(((finite < vmin) | (finite > vmax)).sum())
        return CheckResult(
            False, f"BT {lo:.1f}..{hi:.1f} K outside {vmin:.0f}..{vmax:.0f} K ({bad} pixels)"
        )
    return CheckResult(True)


def check_nan_scanlines(bt: np.ndarray, max_fraction: float) -> CheckResult:
    """Row-structured NaN is a transmission gap. Off-disk NaN is expected, not a fault.

    Only all-NaN rows *between* the first and last rows holding data count: the rows above and
    below the disk are off-disk by geometry.
    """
    values = np.asarray(bt)
    if values.ndim != 2:
        return CheckResult(False, f"expected a 2D frame, got shape {values.shape}")
    has_data = np.isfinite(values).any(axis=1)
    rows = np.flatnonzero(has_data)
    if rows.size == 0:
        return CheckResult(False, "frame is entirely NaN")
    inside = has_data[rows[0] : rows[-1] + 1]
    dropped = int((~inside).sum())
    fraction = dropped / inside.size
    if fraction > max_fraction:
        return CheckResult(
            False,
            f"{dropped} all-NaN scanlines inside the disk ({fraction:.2%} > {max_fraction:.2%})",
        )
    return CheckResult(True)


def check_grid_shape(bt: np.ndarray, expected: tuple[int, int]) -> CheckResult:
    """A changed grid means the product changed. Fail rather than resample."""
    shape = tuple(int(s) for s in np.shape(bt))
    if shape != tuple(expected):
        return CheckResult(
            False, f"grid {shape[0]}x{shape[1]} != expected {expected[0]}x{expected[1]}"
        )
    return CheckResult(True)


def _minutes(timestamps: list) -> np.ndarray:
    def aware(t: datetime | str) -> datetime:
        d = datetime.fromisoformat(t) if isinstance(t, str) else t
        return d if d.tzinfo else d.replace(tzinfo=UTC)

    stamps = sorted(aware(t) for t in timestamps)
    return np.array([(b - a).total_seconds() / 60.0 for a, b in pairwise(stamps)])


def check_cadence(timestamps: list, nominal_min: float, tolerance_min: float) -> CheckResult:
    """Spacing within tolerance; drift breaks the triplet assumption.

    Missing granules (a spacing near a whole multiple of the cadence) and off-grid spacings are
    counted separately, since the first costs triplets and the second breaks them.
    """
    spacing = _minutes(timestamps)
    if spacing.size == 0:
        return CheckResult(True)
    duplicates = int((spacing < tolerance_min).sum())
    steps = np.maximum(np.round(spacing / nominal_min), 1)
    off_grid = int((np.abs(spacing - steps * nominal_min) > tolerance_min).sum())
    missing = int(((steps > 1) & (np.abs(spacing - steps * nominal_min) <= tolerance_min)).sum())
    problems = []
    if duplicates:
        problems.append(f"{duplicates} duplicate timestamps")
    if off_grid:
        problems.append(f"{off_grid} spacings off the {nominal_min:g}-min grid")
    if missing:
        skipped = int((steps[steps > 1] - 1).sum())
        problems.append(f"{missing} gaps ({skipped} missing granules)")
    if problems:
        return CheckResult(False, "; ".join(problems) + f" over {spacing.size + 1} frames")
    return CheckResult(True)


def check_distinct(t0: np.ndarray, t1: np.ndarray, t2: np.ndarray, min_mad: float) -> CheckResult:
    """Reject near-identical frames: a duplicated file or a featureless crop.

    Both teach the model to copy its input, and both pass every per-frame check.
    """
    for name, a, b in (("t0/t1", t0, t1), ("t1/t2", t1, t2)):
        diff = np.abs(np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64))
        diff = diff[np.isfinite(diff)]
        mad = float(diff.mean()) if diff.size else 0.0
        if mad < min_mad:
            return CheckResult(False, f"{name} mean abs difference {mad:.4f} < {min_mad}")
    return CheckResult(True)


def sweep_archive(root: Path, blocklist_path: Path) -> list[Path]:
    """Force a full read of every stored frame to provoke decompression errors.

    A file can write cleanly and fail to decompress later. Failures go to a blocklist.
    Frames are read one at a time, so memory stays at one full disk.
    """
    from antara.data.ingest import load_frame
    from antara.data.types import STORE_SUFFIX

    failed: list[Path] = []
    for path in sorted(root.rglob(f"*{STORE_SUFFIX}")):
        try:
            load_frame(path)
        except Exception:
            failed.append(path)
    if failed:
        blocklist_path.parent.mkdir(parents=True, exist_ok=True)
        known = set(blocklist_path.read_text().split()) if blocklist_path.exists() else set()
        with blocklist_path.open("a") as fh:
            for path in failed:
                if str(path) not in known:
                    fh.write(f"{path}\n")
    return failed


def quarantine(src: Path, dst_dir: Path, reason: str) -> Path:
    """Move a failing granule aside, reason recorded. Never delete."""
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / src.name
    shutil.move(str(src), dst)
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    dst.with_name(dst.name + ".reason.txt").write_text(f"{stamp} {src}\n{reason}\n")
    return dst
