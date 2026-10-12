"""Rapid cloud-top cooling: the infrared sign of a growing storm, found in a densified sequence.

A cell is a connected patch that cooled by at least `cooling_k_per_15min` while already colder
than `max_bt_k`. Each pixel is compared with the coldest pixel within reach of the fastest cloud
motion one step earlier, so a cloud that only moved does not read as cooling: what remains is
cooling no advection explains.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from typing import Any

import numpy as np

from antara.serving import geo, places

KM_PER_PX_AT_NADIR = {"insat3ds": 4.0, "insat3dr": 4.0, "goes19": 2.0, "himawari9": 2.0}


@dataclass(frozen=True)
class Thresholds:
    cooling_k_per_15min: float = 6.0
    max_bt_k: float = 250.0
    deep_bt_k: float = 221.0
    strong_cooling_k_per_15min: float = 10.0
    min_pixels: int = 6
    max_cloud_speed_mps: float = 30.0

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> Thresholds:
        cfg = params.get("nowcast") or {}
        return cls(**{k: type(getattr(cls, k))(v) for k, v in cfg.items() if hasattr(cls, k)})


def cooling(prev: np.ndarray, cur: np.ndarray, minutes: float, motion_px: int) -> np.ndarray:
    """BT change per 15 minutes against the coldest pixel the cloud could have come from."""
    from scipy.ndimage import minimum_filter

    coldest = minimum_filter(np.nan_to_num(prev, nan=np.inf), size=2 * motion_px + 1)
    coldest = np.where(np.isfinite(coldest), coldest, np.nan)
    return (cur - coldest) * (15.0 / minutes)


def detect(
    frames: list[tuple[datetime, str, np.ndarray]],
    th: Thresholds,
    sensor: str,
    geos: dict[str, Any] | None,
    crop: dict[str, Any],
) -> list[dict[str, Any]]:
    """Cells per step of `frames` (time, kind, BT crop), newest step last."""
    from scipy.ndimage import label

    shape = tuple(crop["frame_shape"])
    proj = geo.projection(geos, shape) if geos else None
    lookup = (
        places.crop_places(geos, shape, crop["row"], crop["col"], crop["size"]) if geos else None
    )
    km = KM_PER_PX_AT_NADIR.get(sensor, 4.0) * crop["size"] / frames[0][2].shape[0]
    out = []
    for (t0, k0, a0), (t1, k1, a1) in pairwise(frames):
        minutes = (t1 - t0).total_seconds() / 60
        if minutes <= 0:
            continue
        reach = int(np.ceil(th.max_cloud_speed_mps * minutes * 60 / (km * 1000)))
        rate = cooling(a0, a1, minutes, max(1, reach))
        mask = np.isfinite(rate) & (rate <= -th.cooling_k_per_15min) & (a1 < th.max_bt_k)
        labels, n = label(mask)
        for i in range(1, n + 1):
            cell = labels == i
            px = int(cell.sum())
            if px < th.min_pixels:
                continue
            rows, cols = np.nonzero(cell)
            r, c = float(rows.mean()), float(cols.mean())
            min_bt = float(np.nanmin(a1[cell]))
            mean_rate = float(np.nanmean(rate[cell]))
            scale = crop["size"] / a1.shape[0]
            ll = (
                geo.latlon(proj, crop["row"] + r * scale, crop["col"] + c * scale) if proj else None
            )
            country = None
            if lookup is not None:
                hit = _country(lookup, r / a1.shape[0], c / a1.shape[1])
                country = {"name": hit["name"], "iso2": hit["iso2"]} if hit else None
            severity = (
                "warning"
                if min_bt < th.deep_bt_k or mean_rate <= -th.strong_cooling_k_per_15min
                else "watch"
            )
            out.append(
                {
                    "time": _iso(t1),
                    "from": _iso(t0),
                    "severity": severity,
                    "uses_model_frame": "interpolated" in (k0, k1),
                    "pixel": [round(r, 1), round(c, 1)],
                    "bbox": [int(rows.min()), int(cols.min()), int(rows.max()), int(cols.max())],
                    "latlon": list(ll) if ll else None,
                    "country": country,
                    "area_km2": round(px * km * km),
                    "min_bt_k": round(min_bt, 1),
                    "cooling_k_per_15min": round(mean_rate, 1),
                }
            )
    return out


def _iso(t: datetime) -> str:
    return t.isoformat().replace("+00:00", "Z")


def _country(lookup: dict[str, Any], fy: float, fx: float) -> dict[str, Any] | None:
    n = lookup["grid_size"]
    k = lookup["grid"][min(n - 1, int(fy * n))][min(n - 1, int(fx * n))]
    return lookup["countries"][k] if k >= 0 else None


def to_geojson(alerts: list[dict[str, Any]], sensor: str) -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [a["latlon"][1], a["latlon"][0]]},
                "properties": {"sensor": sensor, **{k: v for k, v in a.items() if k != "latlon"}},
            }
            for a in alerts
            if a["latlon"]
        ],
    }
