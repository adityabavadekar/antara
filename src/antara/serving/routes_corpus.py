"""Router A of the API contract: corpus coverage, frame listing, indexed inference, timeline.

Everything here reads `data_root/frames/<sensor>/index.csv` and the `.h5` files beside it.
Coverage uses the full index; anything that needs pixels only uses rows whose file is local.
"""

from __future__ import annotations

import time
from datetime import timedelta
from typing import Any

import numpy as np
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from antara.config import get_settings
from antara.serving import corpus
from antara.serving.corpus import Frame, SensorConfig, iso
from antara.serving.inference import b64_to_array, compute_metrics, pipeline
from antara.serving.render import quantize_bt, render_error, render_thermal
from antara.serving.telemetry import record_inference

router = APIRouter(tags=["corpus"])

MIN_CROP = 128
MAX_CROP = 1024
DEFAULT_CROP = 512
DEFAULT_TIMELINE_CROP = 384
MAX_TIMELINE_COUNT = 24
MAX_FRAMES_LIMIT = 5000
# Rendered PNGs are capped at this many pixels per side, so a 1024 crop response
# (five images) stays around the size of a 512 one. Metrics are always computed at full resolution.
MAX_IMAGE_SIDE = 512


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _config(sensor: str) -> SensorConfig:
    try:
        return corpus.sensor_config(sensor)
    except corpus.UnknownSensorError:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown sensor '{sensor}'; expected one of {corpus.sensors()}",
        ) from None


def _local_frames(sensor: str) -> list[Frame]:
    frames = corpus.load_frames(sensor)
    if frames is None:
        raise HTTPException(
            status_code=404, detail=f"No index for sensor '{sensor}' at {corpus.index_path(sensor)}"
        )
    return [f for f in frames if f.local]


def _parse_time(value: str, name: str) -> Any:
    try:
        return corpus.parse_time(value)
    except ValueError:
        raise HTTPException(
            status_code=422, detail=f"'{name}' is not an ISO-8601 timestamp: {value!r}"
        ) from None


def _check_size(size: int) -> None:
    if not MIN_CROP <= size <= MAX_CROP:
        raise HTTPException(
            status_code=422, detail=f"'size' must be between {MIN_CROP} and {MAX_CROP}"
        )


def _crop(
    sensor: str, frame: Frame, size: int, center: tuple[int, int] | None
) -> tuple[np.ndarray, dict[str, Any]]:
    arr = corpus.load_pixels(sensor, frame.path)
    shape = (int(arr.shape[0]), int(arr.shape[1]))
    r0, c0, s = corpus.crop_window(shape, size, center)
    info = {"row": r0, "col": c0, "size": s, "frame_shape": list(shape)}
    return arr[r0 : r0 + s, c0 : c0 + s].copy(), info


def _crop_at(sensor: str, frame: Frame, crop: dict[str, Any]) -> np.ndarray:
    """Same window as a previous `_crop`; frames of one sensor share a shape."""
    arr = corpus.load_pixels(sensor, frame.path)
    if list(arr.shape) != crop["frame_shape"]:
        raise HTTPException(
            status_code=409,
            detail=f"{iso(frame.t)} has shape {list(arr.shape)}, expected {crop['frame_shape']}",
        )
    r0, c0, s = crop["row"], crop["col"], crop["size"]
    return arr[r0 : r0 + s, c0 : c0 + s].copy()


def _synthesize(sensor: str, t0: np.ndarray, t2: np.ndarray) -> tuple[np.ndarray, dict[str, Any]]:
    try:
        result = pipeline.synthesize(t0, t2, time_step=0.5)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Synthesis failed: {exc}") from exc
    syn = result["synthesized"]
    pred = b64_to_array(syn["b64"], tuple(syn["shape"])).copy()
    record_inference(sensor, pred)
    return pred, result


def _metrics(pred: np.ndarray, truth: np.ndarray) -> dict[str, float] | None:
    """`compute_metrics` definitions, renamed to the contract keys, plus RMSE on the same mask."""
    mask = np.isfinite(pred) & np.isfinite(truth)
    if not np.any(mask):
        return None
    m = compute_metrics(pred, truth)
    rmse = float(np.sqrt(np.mean((pred[mask] - truth[mask]) ** 2)))
    return {
        "l1_k": m["l1_kelvin"],
        "rmse_k": round(rmse, 3),
        "psnr": m["psnr"],
        "ssim": m["ssim"],
        "max_error_k": m["max_error_kelvin"],
    }


def _model_version() -> str:
    s = get_settings()
    return pipeline.model_version or f"{s.model_name}:{s.model_alias}"


def _parse_center(value: str | None) -> tuple[int, int] | None:
    if value is None or value == "":
        return None
    try:
        r, c = (int(float(x)) for x in value.split(","))
    except ValueError:
        raise HTTPException(status_code=422, detail="'center' must be 'row,col' integers") from None
    return r, c


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/v1/corpus/coverage")
def coverage() -> dict[str, Any]:
    names = corpus.sensors()
    if not names:
        return {"available": False, "reason": "params.yaml lists no data.sensors", "sensors": []}
    out = [corpus.sensor_coverage(s) for s in names]
    if not any(s["available"] for s in out):
        return {
            "available": False,
            "reason": f"no frame index under {get_settings().data_root / 'frames'}",
            "sensors": out,
        }
    return {"available": True, "sensors": out}


@router.get("/v1/frames/{sensor}")
def list_frames(sensor: str, limit: int = Query(200, ge=1, le=MAX_FRAMES_LIMIT)) -> dict[str, Any]:
    cfg = _config(sensor)
    base: dict[str, Any] = {"sensor": sensor, "cadence_min": corpus.minutes(cfg.cadence_min)}
    frames = corpus.load_frames(sensor)
    if frames is None:
        return {
            **base,
            "available": False,
            "reason": f"no index at {corpus.index_path(sensor)}",
            "frames": [],
            "pairs": [],
        }
    pairs = corpus.local_pairs(frames, cfg)
    return {
        **base,
        "available": True,
        "frames": [{"t": iso(f.t), "local": f.local} for f in frames[-limit:]],
        "pairs": pairs[-limit:],
    }


class IndexedInterpolateRequest(BaseModel):
    sensor: str = Field(examples=["insat3ds"])
    t0: str = Field(description="ISO-8601 timestamp of an indexed, locally present frame")
    gap_min: int = Field(60, description="Minutes from T0 to T2; a multiple of the cadence")
    center: list[int] | None = Field(None, description="[row, col] of the crop centre")
    size: int = DEFAULT_CROP
    include_arrays: bool = Field(
        False, description="Also return 8-bit BT codes per frame for client colormaps and probes"
    )


@router.post("/v1/interpolate/indexed")
def interpolate_indexed(req: IndexedInterpolateRequest) -> dict[str, Any]:
    start = time.perf_counter()
    cfg = _config(req.sensor)
    _check_size(req.size)
    if req.gap_min <= 0:
        raise HTTPException(status_code=422, detail="'gap_min' must be positive")
    ratio = req.gap_min / cfg.cadence_min
    if abs(ratio - round(ratio)) > 1e-9:
        raise HTTPException(
            status_code=422,
            detail=f"'gap_min' must be a multiple of the {req.sensor} cadence "
            f"({cfg.cadence_min:g} min)",
        )
    center: tuple[int, int] | None = None
    if req.center is not None:
        if len(req.center) != 2:
            raise HTTPException(status_code=422, detail="'center' must be [row, col]")
        center = (req.center[0], req.center[1])

    t0 = _parse_time(req.t0, "t0")
    local = _local_frames(req.sensor)
    f0 = corpus.find_frame(local, t0, cfg.tolerance_min)
    if f0 is None:
        raise HTTPException(
            status_code=404,
            detail=f"No local {req.sensor} frame at {iso(t0)} "
            f"(within {cfg.tolerance_min:g} min); see /v1/frames/{req.sensor}",
        )
    t2_want = f0.t + timedelta(minutes=req.gap_min)
    f2 = corpus.find_frame(local, t2_want, cfg.tolerance_min)
    if f2 is None or f2 is f0:
        raise HTTPException(
            status_code=404,
            detail=f"No local {req.sensor} frame at T2 = {iso(t2_want)} "
            f"(T0 + {req.gap_min} min); see /v1/frames/{req.sensor}",
        )
    t1 = f0.t + (f2.t - f0.t) / 2
    f1 = corpus.find_frame(local, t1, cfg.tolerance_min)

    a0, crop = _crop(req.sensor, f0, req.size, center)
    a2 = _crop_at(req.sensor, f2, crop)
    truth = _crop_at(req.sensor, f1, crop) if f1 is not None else None

    pred, result = _synthesize(req.sensor, a0, a2)
    blend = 0.5 * (a0 + a2)

    abs_err = np.abs(pred - truth) if truth is not None else None
    stats = result["synthesized"]["stats"]
    return {
        "sensor": req.sensor,
        "t0": iso(f0.t),
        "t1": iso(f1.t if f1 is not None else t1),
        "t2": iso(f2.t),
        "gap_min": req.gap_min,
        "crop": crop,
        "images": {
            "t0": render_thermal(a0, MAX_IMAGE_SIDE),
            "t1_pred": render_thermal(pred, MAX_IMAGE_SIDE),
            "t1_truth": render_thermal(truth, MAX_IMAGE_SIDE) if truth is not None else None,
            "t2": render_thermal(a2, MAX_IMAGE_SIDE),
            "abs_error": render_error(abs_err, MAX_IMAGE_SIDE) if abs_err is not None else None,
        },
        "arrays": {
            "t0": quantize_bt(a0, MAX_IMAGE_SIDE),
            "t1_pred": quantize_bt(pred, MAX_IMAGE_SIDE),
            "t1_truth": quantize_bt(truth, MAX_IMAGE_SIDE) if truth is not None else None,
            "t2": quantize_bt(a2, MAX_IMAGE_SIDE),
        }
        if req.include_arrays
        else None,
        "metrics": {
            "model": _metrics(pred, truth) if truth is not None else None,
            "blend": _metrics(blend, truth) if truth is not None else None,
        },
        "stats": {
            "t1_pred": {k: stats.get(k) for k in ("bt_min", "bt_max", "bt_mean", "nan_fraction")}
        },
        "latency_ms": result["latency_ms"],
        "total_ms": round((time.perf_counter() - start) * 1000, 1),
        "backend": pipeline.backend,
        "model_version": _model_version(),
    }


@router.get("/v1/timeline/{sensor}")
def timeline(
    sensor: str,
    start: str | None = None,
    count: int = Query(6, ge=2, le=MAX_TIMELINE_COUNT),
    size: int = DEFAULT_TIMELINE_CROP,
    center: str | None = None,
) -> dict[str, Any]:
    t_start = time.perf_counter()
    cfg = _config(sensor)
    _check_size(size)
    ctr = _parse_center(center)
    local = _local_frames(sensor)
    if not local:
        raise HTTPException(status_code=404, detail=f"No local {sensor} frames on disk")

    if start is None:
        chosen = local[-count:]
    else:
        ts = _parse_time(start, "start")
        tol = timedelta(minutes=cfg.tolerance_min)
        first = next((i for i, f in enumerate(local) if f.t >= ts - tol), None)
        if first is None:
            raise HTTPException(
                status_code=404,
                detail=f"No local {sensor} frame at or after {iso(ts)}; last local is "
                f"{iso(local[-1].t)}",
            )
        chosen = local[first : first + count]

    crop: dict[str, Any] | None = None
    out: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    model_ms = 0.0
    prev: tuple[Frame, np.ndarray] | None = None
    for f in chosen:
        if crop is None:
            arr, crop = _crop(sensor, f, size, ctr)
        else:
            arr = _crop_at(sensor, f, crop)
        if prev is not None:
            f0, a0 = prev
            gap = (f.t - f0.t).total_seconds() / 60
            if abs(gap - cfg.cadence_min) <= cfg.tolerance_min:
                pred, result = _synthesize(sensor, a0, arr)
                model_ms += result["latency_ms"]
                out.append(
                    {
                        "t": iso(f0.t + (f.t - f0.t) / 2),
                        "kind": "interpolated",
                        "image": render_thermal(pred),
                    }
                )
            else:
                skipped.append({"t0": iso(f0.t), "t2": iso(f.t), "reason": f"gap {gap:.0f} min"})
        out.append({"t": iso(f.t), "kind": "native", "image": render_thermal(arr)})
        prev = (f, arr)

    return {
        "sensor": sensor,
        "cadence_min": corpus.minutes(cfg.cadence_min),
        "densified_cadence_min": corpus.minutes(cfg.cadence_min / 2),
        "crop": crop,
        "frames": out,
        "skipped_pairs": skipped,
        "latency_ms": round((time.perf_counter() - t_start) * 1000, 1),
        "model_ms": round(model_ms, 1),
        "backend": pipeline.backend,
        "model_version": _model_version(),
    }
