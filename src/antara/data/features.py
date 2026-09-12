"""Repair, normalize, crop, pair: from indexed frames to a triplet manifest.

Geometry and tolerances come from `params.yaml`.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

from antara.data.ingest import FrameMeta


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
    raise NotImplementedError


def valid_mask(bt: np.ndarray, sensor: str, vmin: float, vmax: float) -> np.ndarray:
    """Pixels carrying a real measurement.

    Sensor-specific: INSAT's saturated count maps to a plausible temperature, so
    finiteness alone accepts fill.
    """
    raise NotImplementedError


def normalize(bt: np.ndarray, band_min: float, band_max: float) -> np.ndarray:
    """Clip to the normalization band and scale to [0, 1]. Narrower than the physical bounds."""
    raise NotImplementedError


def denormalize(x: np.ndarray, band_min: float, band_max: float) -> np.ndarray:
    """Back to Kelvin. Metrics need physical units; MAE in [0,1] is unreadable."""
    raise NotImplementedError


def choose_roi(
    frames: list[np.ndarray], crop_size: int, full_shape: tuple[int, int]
) -> tuple[int, int, int, int]:
    """Locate the most convectively active crop across a window.

    Scores coldness plus temporal variance, rejects mostly-off-disk regions, box-filters
    before argmax. Fixed per sensor and window, so every triplet shares a grid.
    """
    raise NotImplementedError


def build_triplets(
    frames: list[FrameMeta], gap_min: float, tolerance_min: float
) -> Iterator[Triplet]:
    """Pair consecutive frames matching `gap_min`.

    Both intervals are checked, so a missing frame breaks the triplet rather than
    silently widening the gap.
    """
    raise NotImplementedError


def chronological_split(
    triplets: list[Triplet], ratios: dict[str, float]
) -> dict[str, list[Triplet]]:
    """Split at whole event-window boundaries.

    Never random: consecutive frames are near-identical, so a random split leaks.
    """
    raise NotImplementedError


def cache_frame(meta: FrameMeta, roi: tuple[int, int, int, int], cache_dir: Path) -> Path:
    """Write the repaired, cropped frame once. Every frame is touched once per epoch."""
    raise NotImplementedError


def write_manifest(split: dict[str, list[Triplet]], dst: Path, code_sha: str | None = None) -> Path:
    """Write the manifest with the git SHA, which carries lineage across Kaggle."""
    raise NotImplementedError
