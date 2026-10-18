"""GET /v1/config: domain values for the web UI, from params.yaml and the serving modules."""

from __future__ import annotations

import json
import threading
import time
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import Response

from antara.config import BT_PHYSICAL_MAX_K, BT_PHYSICAL_MIN_K, get_params, get_settings
from antara.serving import cache, corpus
from antara.serving.render import CONTROL_POINTS
from antara.serving.routes_corpus import (
    DEFAULT_TIMELINE_CROP,
    MAX_CROP,
    MAX_TIMELINE_COUNT,
    MIN_CROP,
)
from antara.serving.routes_upload import DEFAULT_UPLOAD_GAP_MIN
from antara.serving.uploads import FORMATS, MAX_UPLOAD_BYTES

router = APIRouter(tags=["platform"])

CACHE_CONTROL = "public, max-age=300"
LOCAL_TTL_S = 60.0


def _metrics(cloud_k: float) -> list[dict[str, Any]]:
    k = f"{cloud_k:g}"

    def m(key: str, label: str, unit: str, digits: int, higher: bool) -> dict[str, Any]:
        return {
            "key": key,
            "label": label,
            "unit": unit,
            "digits": digits,
            "higher_is_better": higher,
        }

    return [
        m("ssim", "SSIM", "", 3, True),
        m("psnr", "PSNR", "dB", 2, True),
        m("l1_k", "MAE", "K", 2, False),
        m("rmse_k", "RMSE", "K", 2, False),
        m("mse_k2", "MSE", "K²", 2, False),
        m(f"dice_{int(cloud_k)}k", f"Dice (cloud < {k} K)", "", 3, True),
        m("centroid_shift_px", "Centroid shift", "px", 1, False),
        m("max_error_k", "Max error", "K", 2, False),
    ]


def _pair(v: Any) -> list[float]:
    lo, hi = v
    return [float(lo), float(hi)]


def _visible_regions(
    sensor: str, regions: list[dict[str, Any]], geos: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Regions inside the sensor's disk with margin; viewing angles near the limb are unusable."""
    if not geos:
        return []
    from antara.serving import geo

    n = int(geos["native_px"])
    p = geo.projection(geos, (n, n))
    out = []
    for r in regions:
        px = geo.pixel(p, float(r["lat"]), float(r["lon"]))
        if px is not None and min(px[0], px[1], n - px[0], n - px[1]) > n * 0.12:
            out.append(
                {
                    "id": str(r["id"]),
                    "label": str(r["label"]),
                    "lat": float(r["lat"]),
                    "lon": float(r["lon"]),
                }
            )
    return out


def visible_regions(sensor: str) -> list[dict[str, Any]]:
    params = get_params()
    geos = (params.get("data", {}).get("geos") or {}).get(sensor)
    return _visible_regions(sensor, (params.get("display") or {}).get("regions") or [], geos)


def _static(params: dict[str, Any]) -> dict[str, Any]:
    data = params.get("data", {})
    display = params.get("display", {})
    labels = data.get("sensor_labels") or {}
    bands = data.get("bands") or {}
    geos = data.get("geos") or {}
    regions = display.get("default_region") or {}
    dataset_url = data.get("dataset_url")
    attribution = (params.get("publish") or {}).get("attribution") or {}
    sensors = []
    for s in data.get("sensors", []):
        cfg = corpus.sensor_config(s)
        sensors.append(
            {
                "id": s,
                "label": str(labels.get(s, s)),
                "band": bands.get(s),
                "cadence_min": corpus.minutes(cfg.cadence_min),
                "gaps_min": cfg.triplet_gaps(),
                "sub_lon_deg": (geos.get(s) or {}).get("sub_lon_deg"),
                "default_region": regions.get(s),
                "regions": _visible_regions(s, display.get("regions") or [], geos.get(s)),
                "dataset_url": dataset_url.format(sensor=s) if dataset_url else None,
                "attribution": attribution.get(s),
            }
        )
    cloud_k = float(params.get("evaluate", {}).get("cloud_dice_thresholds_k", [240.0])[0])
    return {
        "sensors": sensors,
        "bt_display_k": _pair(display["bt_display_k"]),
        "bt_valid_k": [BT_PHYSICAL_MIN_K, BT_PHYSICAL_MAX_K],
        "error_display_k": _pair(display["error_display_k"]),
        "cloud_threshold_k": cloud_k,
        "bt_classes": [
            {
                "below_k": None if c.get("below_k") is None else float(c["below_k"]),
                "label": str(c["label"]),
            }
            for c in display.get("bt_classes", [])
        ],
        "legend_ticks_k": [float(t) for t in display.get("legend_ticks_k", [])],
        "legend_zones_k": [
            {"from_k": float(z["from_k"]), "to_k": float(z["to_k"]), "label": str(z["label"])}
            for z in display.get("legend_zones_k", [])
        ],
        "crop": {
            "sizes": [int(x) for x in display.get("crop_sizes", [])],
            "default": int(display["crop_default"]),
            "timeline_default": DEFAULT_TIMELINE_CROP,
            "timeline_max_frames": MAX_TIMELINE_COUNT,
            "min": MIN_CROP,
            "max": MAX_CROP,
        },
        "upload": {
            "max_bytes": MAX_UPLOAD_BYTES,
            "formats": list(FORMATS),
            "default_gap_min": DEFAULT_UPLOAD_GAP_MIN,
        },
        "colormaps": {
            name: {"stops": [[p, list(rgb)] for p, rgb in points]}
            for name, points in CONTROL_POINTS.items()
        },
        "metrics": _metrics(cloud_k),
    }


def _local_count(sensor: str) -> int:
    frames = corpus.load_frames(sensor)
    return sum(1 for f in frames if f.local) if frames else 0


class _Cache:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.params: dict[str, Any] | None = None
        self.static: dict[str, Any] | None = None
        self.local: dict[str, tuple[str, int | None, float, int]] = {}


_cache = _Cache()


def clear_cache() -> None:
    with _cache.lock:
        _cache.params = None
        _cache.static = None
        _cache.local.clear()


def _local_frames(sensor: str) -> int:
    root = str(get_settings().data_root)
    mtime = corpus.index_mtime(sensor)
    now = time.monotonic()
    with _cache.lock:
        hit = _cache.local.get(sensor)
    if hit and hit[0] == root and hit[1] == mtime and now - hit[2] < LOCAL_TTL_S:
        return hit[3]
    n = _local_count(sensor)
    with _cache.lock:
        _cache.local[sensor] = (root, mtime, now, n)
    return n


def build_config() -> dict[str, Any]:
    params = get_params()
    with _cache.lock:
        static = _cache.static if _cache.params is params else None
    if static is None:
        static = _static(params)
        with _cache.lock:
            _cache.params, _cache.static = params, static
    return {
        **static,
        "sensors": [{**s, "local_frames": _local_frames(s["id"])} for s in static["sensors"]],
    }


@router.get("/v1/config", response_model=None)
def config(request: Request) -> Response:
    body = json.dumps(build_config(), separators=(",", ":"), ensure_ascii=False).encode()
    return cache.conditional(request, body, "config", "application/json", CACHE_CONTROL)
