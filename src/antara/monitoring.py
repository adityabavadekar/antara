"""Drift detection and Prometheus collectors."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class DriftResult:
    name: str
    statistic: float
    threshold: float
    drifted: bool
    p_value: float | None = None
    n_reference: int = 0
    n_current: int = 0


def bt_histogram(bt: np.ndarray, bins: int, vmin: float, vmax: float) -> np.ndarray:
    """Normalised BT histogram, NaN excluded. Fixed edges, so windows are comparable."""
    raise NotImplementedError


def ks_drift(reference: np.ndarray, current: np.ndarray, p_threshold: float) -> DriftResult:
    """Two-sample KS test. Subsample first, or millions of pixels make every p-value tiny."""
    raise NotImplementedError


def psi_drift(
    reference: np.ndarray, current: np.ndarray, bins: int, threshold: float
) -> DriftResult:
    """Population Stability Index. Bounded and sample-size independent, unlike KS."""
    raise NotImplementedError


def prediction_drift(
    stats: dict[str, float], reference: dict[str, tuple[float, float]]
) -> list[DriftResult]:
    """Prediction statistics against expected ranges: the only signal without ground truth."""
    raise NotImplementedError


def surrogate_confidence(scene_stats: dict[str, float], model_path: Path) -> float:
    """Predicted SSIM from scene statistics (`design.md §4`). Needs no ground truth."""
    raise NotImplementedError


def shadow_ssim(sensor: str, window: str) -> float | None:
    """Measured SSIM on a high-cadence sensor, as a proxy for INSAT quality."""
    raise NotImplementedError


def retrain_decision(
    drift: list[DriftResult],
    shadow: float | None,
    ssim_floor: float,
    min_new_frames: int,
    new_frames: int,
) -> tuple[bool, str]:
    """Whether to retrain, and the reason logged as an MLflow tag.

    Needs a trigger *and* new data: retraining an unchanged corpus reproduces the model.
    """
    raise NotImplementedError


def collectors() -> None:
    """Register Prometheus metrics: latency, errors, served version, drift, shadow SSIM."""
    raise NotImplementedError
