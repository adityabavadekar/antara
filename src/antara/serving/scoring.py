"""Per-request quality metrics of a synthesized frame against its truth, in Kelvin.

The SSIM map and cold-cloud Dice reuse the training definitions (`antara.training.losses.ssim_map`,
`antara.training.metrics.dice`), so the numbers the UI shows are the ones MLflow logs. Pixels
where either field is NaN (off-disk space, missing data) are excluded everywhere.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import torch

from antara.serving.inference import DEFAULT_NORM_MAX_K, DEFAULT_NORM_MIN_K, compute_metrics
from antara.training.losses import ssim_map as _ssim_map_t
from antara.training.metrics import dice as _dice_t

CLOUD_THRESHOLD_K = 240.0
# 7x7 SSIM window: the map is undefined within 3 px of the border.
_SSIM_HALF = 3


def _norm(a: np.ndarray, fill_k: float, mask: np.ndarray) -> torch.Tensor:
    """[1, 1, H, W] tensor on the serving normalization band, `fill_k` outside `mask`."""
    span = DEFAULT_NORM_MAX_K - DEFAULT_NORM_MIN_K
    x = np.where(mask, a, fill_k).astype(np.float32)
    x = np.clip((x - DEFAULT_NORM_MIN_K) / span, 0.0, 1.0)
    return torch.from_numpy(np.ascontiguousarray(x))[None, None]


def dice_cold(pred: np.ndarray, truth: np.ndarray, threshold_k: float = CLOUD_THRESHOLD_K) -> float:
    """Dice of the < threshold masks over the jointly valid pixels; 1.0 when both are clear."""
    mask = np.isfinite(pred) & np.isfinite(truth)
    # Masked-out pixels are filled warm, so they are never cold in either mask.
    p = _norm(pred, DEFAULT_NORM_MAX_K, mask)
    t = _norm(truth, DEFAULT_NORM_MAX_K, mask)
    thr = (threshold_k - DEFAULT_NORM_MIN_K) / (DEFAULT_NORM_MAX_K - DEFAULT_NORM_MIN_K)
    return float(_dice_t(p, t, thr)[0])


def cold_centroid(
    a: np.ndarray, threshold_k: float = CLOUD_THRESHOLD_K
) -> tuple[float, float] | None:
    """(row, col) centroid of pixels colder than the threshold, or None when there are none."""
    rows, cols = np.nonzero(np.isfinite(a) & (a < threshold_k))
    if rows.size == 0:
        return None
    return float(rows.mean()), float(cols.mean())


def centroid_shift_px(
    pred: np.ndarray, truth: np.ndarray, threshold_k: float = CLOUD_THRESHOLD_K
) -> float | None:
    """Distance in pixels between the cold-cloud centroids of prediction and truth.

    Both are taken over the jointly valid pixels, so a NaN region in one field does not move the
    other's centroid. None when either has no cold pixels.
    """
    mask = np.isfinite(pred) & np.isfinite(truth)
    cp = cold_centroid(np.where(mask, pred, np.nan), threshold_k)
    ct = cold_centroid(np.where(mask, truth, np.nan), threshold_k)
    if cp is None or ct is None:
        return None
    return math.hypot(cp[0] - ct[0], cp[1] - ct[1])


def ssim_map(pred: np.ndarray, truth: np.ndarray) -> np.ndarray | None:
    """Per-pixel SSIM on the full grid; NaN on the 3 px border and where either input is NaN."""
    h, w = pred.shape
    if h <= 2 * _SSIM_HALF or w <= 2 * _SSIM_HALF:
        return None
    mask = np.isfinite(pred) & np.isfinite(truth)
    if not mask.any():
        return None
    # Same fill as `compute_metrics`, so the map's mean tracks the reported SSIM.
    with torch.no_grad():
        m = _ssim_map_t(
            _norm(pred, DEFAULT_NORM_MIN_K, mask), _norm(truth, DEFAULT_NORM_MIN_K, mask)
        )
    out = np.full((h, w), np.nan, dtype=np.float32)
    out[_SSIM_HALF : h - _SSIM_HALF, _SSIM_HALF : w - _SSIM_HALF] = m[0, 0].numpy()
    out[~mask] = np.nan
    return out


def _round(x: float | None, nd: int) -> float | None:
    if x is None or not math.isfinite(x):
        return None
    return round(float(x), nd)


def score(pred: np.ndarray, truth: np.ndarray) -> dict[str, Any] | None:
    """The contract's metric block, or None when prediction and truth share no valid pixel."""
    mask = np.isfinite(pred) & np.isfinite(truth)
    if not np.any(mask):
        return None
    m = compute_metrics(pred, truth)
    diff = (pred[mask] - truth[mask]).astype(np.float64)
    mse = float(np.mean(diff**2))
    return {
        "l1_k": m["l1_kelvin"],
        "mae_k": m["l1_kelvin"],
        "rmse_k": round(math.sqrt(mse), 3),
        "mse_k2": round(mse, 3),
        "psnr": m["psnr"],
        "ssim": m["ssim"],
        "max_error_k": m["max_error_kelvin"],
        f"dice_{int(CLOUD_THRESHOLD_K)}k": round(dice_cold(pred, truth), 4),
        "centroid_shift_px": _round(centroid_shift_px(pred, truth), 2),
    }
