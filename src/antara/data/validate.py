"""Pandera contracts, run before `features`. Bounds come from `params.yaml`."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    reason: str | None = None


def check_bt_range(bt: np.ndarray, vmin: float, vmax: float) -> CheckResult:
    """Physical plausibility. Outside these is a decode or calibration fault."""
    raise NotImplementedError


def check_nan_scanlines(bt: np.ndarray, max_fraction: float) -> CheckResult:
    """Row-structured NaN is a transmission gap. Off-disk NaN is expected, not a fault."""
    raise NotImplementedError


def check_grid_shape(bt: np.ndarray, expected: tuple[int, int]) -> CheckResult:
    """A changed grid means the product changed. Fail rather than resample."""
    raise NotImplementedError


def check_cadence(timestamps: list, nominal_min: float, tolerance_min: float) -> CheckResult:
    """Spacing within tolerance; drift breaks the triplet assumption."""
    raise NotImplementedError


def check_distinct(t0: np.ndarray, t1: np.ndarray, t2: np.ndarray, min_mad: float) -> CheckResult:
    """Reject near-identical frames: a duplicated file or a featureless crop.

    Both teach the model to copy its input, and both pass every per-frame check.
    """
    raise NotImplementedError


def sweep_archive(root: Path, blocklist_path: Path) -> list[Path]:
    """Force a full read of every stored frame to provoke decompression errors.

    A file can write cleanly and fail to decompress later. Failures go to a blocklist.
    """
    raise NotImplementedError


def quarantine(src: Path, dst_dir: Path, reason: str) -> Path:
    """Move a failing granule aside, reason recorded. Never delete."""
    raise NotImplementedError
