"""Score 15-minute INSAT-3DS frames against INSAT-3DR, which scans at the 3DS midpoints.

3DR sits at a different longitude, so its scan is reprojected onto the 3DS grid through nominal
navigation, and the mean offset between the two instruments is measured on training-window pairs
and removed from the test pairs. Parallax between the two views (a pixel or two for tall clouds)
remains and counts against every method equally.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import numpy as np

from antara.serving import geo

TOLERANCE = timedelta(minutes=1)


@dataclass
class Triple:
    t0: datetime
    t1: datetime
    t2: datetime
    split: str


def triples(
    sensor_times: list[datetime],
    truth_times: list[datetime],
    cadence_min: float,
    split_ratios: tuple[float, float, float],
) -> list[Triple]:
    """3DS pairs one cadence apart with a 3DR scan at the midpoint, labelled by 3DS time window."""
    times = sorted(sensor_times)
    truth = sorted(truth_times)
    n = len(times)
    if n < 3:
        return []
    r_train, _, r_test = split_ratios
    cut_val = times[min(int(n * r_train), n - 1)]
    cut_test = times[min(int(n * (1.0 - r_test)), n - 1)]
    present = set(times)
    step = timedelta(minutes=cadence_min)
    out = []
    for t0 in times:
        t2 = t0 + step
        if t2 not in present:
            continue
        mid = t0 + step / 2
        hit = next((t for t in truth if abs(t - mid) <= TOLERANCE), None)
        if hit is None:
            continue
        split = "train" if t2 <= cut_val else "test" if t0 >= cut_test else "val"
        out.append(Triple(t0, hit, t2, split))
    return out


def reproject(
    truth: np.ndarray,
    truth_proj: dict[str, float],
    target_proj: dict[str, float],
    row0: int,
    col0: int,
    size: int,
) -> np.ndarray:
    """The truth scan sampled at the target grid's crop pixels (bilinear), NaN where unseen."""
    from scipy.ndimage import map_coordinates

    rows, cols = np.mgrid[row0 : row0 + size, col0 : col0 + size]
    lat, lon = geo.latlon_grid(target_proj, rows, cols)
    r, c = geo.pixel_grid(truth_proj, lat, lon)
    valid = np.isfinite(r) & np.isfinite(c)
    src = np.asarray(truth, dtype=np.float32)
    finite = np.isfinite(src)
    filled = np.where(finite, src, 0.0)
    coords = [np.where(valid, r, 0), np.where(valid, c, 0)]
    value = map_coordinates(filled, coords, order=1, mode="constant", cval=0.0)
    weight = map_coordinates(finite.astype(np.float32), coords, order=1, mode="constant", cval=0.0)
    out = np.where(valid & (weight > 0.99), value / np.maximum(weight, 1e-6), np.nan)
    return out.astype(np.float32)


def scores(pred: np.ndarray, truth: np.ndarray, norm_range_k: float) -> dict[str, float]:
    """MAE, RMSE (K) and SSIM over pixels valid in both."""
    from skimage.metrics import structural_similarity

    ok = np.isfinite(pred) & np.isfinite(truth)
    if ok.mean() < 0.9:
        return {}
    err = pred[ok] - truth[ok]
    fill = float(np.nanmean(truth))
    a = np.where(ok, pred, fill) / norm_range_k
    b = np.where(ok, truth, fill) / norm_range_k
    return {
        "mae_k": float(np.abs(err).mean()),
        "rmse_k": float(np.sqrt((err**2).mean())),
        "bias_k": float(err.mean()),
        "ssim": float(structural_similarity(a, b, data_range=1.0)),
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, float]:
    out: dict[str, float] = {}
    for method in ("model", "blend", "persistence"):
        for metric in ("mae_k", "rmse_k", "ssim", "bias_k"):
            v = [r[method][metric] for r in rows if metric in r.get(method, {})]
            if v:
                out[f"{method}_{metric}"] = float(np.mean(v))
    out["pairs"] = float(len(rows))
    return out
