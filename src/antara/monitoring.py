"""Drift detection and Prometheus collectors."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

# A z-score beyond this is a drift signal: ~0.3 % false alarms under a normal reference.
Z_THRESHOLD = 3.0

# PSI bins with no mass would make ln(p / q) infinite; this floor keeps the index finite.
PSI_EPS = 1e-4

# std floors for z-scores: a reference of near-identical frames must not turn noise into drift.
Z_STD_FLOOR = {"bt_mean": 0.5, "bt_std": 0.5, "cloud_fraction": 0.01, "nan_fraction": 0.01}
Z_STD_FLOOR_DEFAULT = 1e-6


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
    values = np.asarray(bt, dtype=np.float64).ravel()
    values = values[np.isfinite(values)]
    # Clip rather than drop: a pixel outside the range is still mass in the outermost bin.
    counts, _ = np.histogram(np.clip(values, vmin, vmax), bins=bins, range=(vmin, vmax))
    total = counts.sum()
    if total == 0:
        return np.zeros(bins, dtype=np.float64)
    return counts / total


def ks_drift(
    reference: np.ndarray,
    current: np.ndarray,
    p_threshold: float,
    sample_size: int = 20_000,
    seed: int = 0,
) -> DriftResult:
    """Two-sample KS test. Subsample first, or millions of pixels make every p-value tiny."""
    return _ks(reference, current, p_threshold, sample_size, seed)


def _finite(a: np.ndarray) -> np.ndarray:
    values = np.asarray(a, dtype=np.float64).ravel()
    return values[np.isfinite(values)]


def _subsample(values: np.ndarray, size: int, rng: np.random.Generator) -> np.ndarray:
    if values.size <= size:
        return values
    return rng.choice(values, size=size, replace=False)


def _ks(
    reference: np.ndarray,
    current: np.ndarray,
    p_threshold: float,
    sample_size: int = 20_000,
    seed: int = 0,
) -> DriftResult:
    from scipy.stats import ks_2samp

    ref, cur = _finite(reference), _finite(current)
    if ref.size == 0 or cur.size == 0:
        return DriftResult("ks_bt", float("nan"), p_threshold, False, None, ref.size, cur.size)
    rng = np.random.default_rng(seed)
    ref_s, cur_s = _subsample(ref, sample_size, rng), _subsample(cur, sample_size, rng)
    res = ks_2samp(ref_s, cur_s)
    statistic, p_value = float(res.statistic), float(res.pvalue)
    return DriftResult(
        name="ks_bt",
        statistic=statistic,
        threshold=p_threshold,
        drifted=p_value < p_threshold,
        p_value=p_value,
        n_reference=int(ref_s.size),
        n_current=int(cur_s.size),
    )


def psi_drift(
    reference: np.ndarray,
    current: np.ndarray,
    bins: int,
    threshold: float,
    vmin: float = 180.0,
    vmax: float = 330.0,
) -> DriftResult:
    """Population Stability Index. Bounded and sample-size independent, unlike KS.

    `reference` and `current` are raw BT samples (NaN ignored), binned on fixed edges over
    `vmin..vmax` so the index means the same thing for any two windows.
    """
    ref_hist = bt_histogram(reference, bins, vmin, vmax)
    cur_hist = bt_histogram(current, bins, vmin, vmax)
    return psi_from_histograms(
        ref_hist,
        cur_hist,
        threshold,
        n_reference=int(np.isfinite(reference).sum()),
        n_current=int(np.isfinite(current).sum()),
    )


def psi(ref_hist: np.ndarray, cur_hist: np.ndarray, eps: float = PSI_EPS) -> float:
    """PSI between two normalised histograms on the same edges."""
    p = np.clip(np.asarray(ref_hist, dtype=np.float64), eps, None)
    q = np.clip(np.asarray(cur_hist, dtype=np.float64), eps, None)
    p, q = p / p.sum(), q / q.sum()
    return float(np.sum((q - p) * np.log(q / p)))


def psi_from_histograms(
    ref_hist: np.ndarray,
    cur_hist: np.ndarray,
    threshold: float,
    n_reference: int = 0,
    n_current: int = 0,
) -> DriftResult:
    """PSI as a `DriftResult`, for a reference kept as a cached histogram rather than pixels."""
    if not np.any(ref_hist) or not np.any(cur_hist):
        return DriftResult("psi_bt", float("nan"), threshold, False, None, n_reference, n_current)
    value = psi(ref_hist, cur_hist)
    return DriftResult(
        name="psi_bt",
        statistic=value,
        threshold=threshold,
        drifted=value > threshold,
        n_reference=n_reference,
        n_current=n_current,
    )


def prediction_drift(
    stats: dict[str, float], reference: dict[str, tuple[float, float]]
) -> list[DriftResult]:
    """Prediction statistics against expected ranges: the only signal without ground truth.

    `reference` maps a statistic to its (mean, std) over reference frames; each statistic present
    in both yields a `{name}_z` test, |x - mean| / max(std, floor) against `Z_THRESHOLD`.
    Non-finite statistics are skipped rather than reported as drift.
    """
    out = []
    for name, (mean, std) in reference.items():
        value = stats.get(name)
        if value is None or not np.isfinite(value) or not np.isfinite(mean):
            continue
        floor = Z_STD_FLOOR.get(name, Z_STD_FLOOR_DEFAULT)
        scale = max(float(std), floor) if np.isfinite(std) else floor
        z = abs(float(value) - float(mean)) / scale
        out.append(DriftResult(f"{name}_z", z, Z_THRESHOLD, z > Z_THRESHOLD))
    return out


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
    triggers = []
    drifted = [d.name for d in drift if d.drifted]
    if drifted:
        triggers.append(f"drift in {', '.join(drifted)}")
    if shadow is not None and np.isfinite(shadow) and shadow < ssim_floor:
        triggers.append(f"shadow SSIM {shadow:.3f} below floor {ssim_floor:.3f}")
    data = f"{new_frames} new frames since last training run"
    if not triggers:
        return False, f"no drift; {data}"
    trigger = "; ".join(triggers)
    if new_frames < min_new_frames:
        return False, f"{trigger}; but only {data} (< {min_new_frames} required)"
    return True, f"{trigger}; {data} (>= {min_new_frames})"


def collectors() -> None:
    """Register Prometheus metrics: latency, errors, served version, drift, shadow SSIM."""
    raise NotImplementedError
