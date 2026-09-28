"""Router A of the API contract: corpus coverage, frame listing, indexed inference, timeline.

Everything here reads `data_root/frames/<sensor>/index.csv` and the `.h5` files beside it.
Coverage uses the full index; anything that needs pixels only uses rows whose file is local.
"""

from __future__ import annotations

import tempfile
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any, Literal

import numpy as np
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from antara.config import get_settings
from antara.serving import cache, corpus, scoring
from antara.serving.corpus import Frame, SensorConfig, iso
from antara.serving.inference import b64_to_array, pipeline
from antara.serving.render import (
    nearest_palette_index,
    palette_image,
    quantize_bt,
    render_error,
    render_ssim,
    render_thermal,
)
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
    return corpus.crop_kelvin(arr, r0, c0, s), info


def _crop_at(sensor: str, frame: Frame, crop: dict[str, Any]) -> np.ndarray:
    """Same window as a previous `_crop`; frames of one sensor share a shape."""
    arr = corpus.load_pixels(sensor, frame.path)
    if list(arr.shape) != crop["frame_shape"]:
        raise HTTPException(
            status_code=409,
            detail=f"{iso(frame.t)} has shape {list(arr.shape)}, expected {crop['frame_shape']}",
        )
    return corpus.crop_kelvin(arr, crop["row"], crop["col"], crop["size"])


def _synthesize(
    sensor: str | None, t0: np.ndarray, t2: np.ndarray
) -> tuple[np.ndarray, dict[str, Any]]:
    """Run the served model; `sensor=None` (an upload of unknown origin) skips live telemetry."""
    try:
        result = pipeline.synthesize(t0, t2, time_step=0.5)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Synthesis failed: {exc}") from exc
    syn = result["synthesized"]
    pred = b64_to_array(syn["b64"], tuple(syn["shape"])).copy()
    if sensor is not None:
        record_inference(sensor, pred)
    return pred, result


def _metrics(pred: np.ndarray, truth: np.ndarray) -> dict[str, Any] | None:
    """The contract's metric block (see `scoring.score`); None without a shared valid pixel."""
    return scoring.score(pred, truth)


def interpolation_payload(
    sensor: str | None,
    a0: np.ndarray,
    a2: np.ndarray,
    truth: np.ndarray | None,
    include_arrays: bool,
) -> dict[str, Any]:
    """Model + blend on one crop: images, optional arrays, metrics, stats and latency.

    Shared by the indexed and upload endpoints, so both answer the same shape.
    """
    pred, result = _synthesize(sensor, a0, a2)
    blend = 0.5 * (a0 + a2)
    abs_err = np.abs(pred - truth) if truth is not None else None
    ssim_px = scoring.ssim_map(pred, truth) if truth is not None else None
    stats = result["synthesized"]["stats"]
    return {
        "images": {
            "t0": render_thermal(a0, MAX_IMAGE_SIDE),
            "t1_pred": render_thermal(pred, MAX_IMAGE_SIDE),
            "t1_truth": render_thermal(truth, MAX_IMAGE_SIDE) if truth is not None else None,
            "t2": render_thermal(a2, MAX_IMAGE_SIDE),
            "abs_error": render_error(abs_err, MAX_IMAGE_SIDE) if abs_err is not None else None,
            "ssim_map": render_ssim(ssim_px, MAX_IMAGE_SIDE) if ssim_px is not None else None,
        },
        "arrays": {
            "t0": quantize_bt(a0, MAX_IMAGE_SIDE),
            "t1_pred": quantize_bt(pred, MAX_IMAGE_SIDE),
            "t1_truth": quantize_bt(truth, MAX_IMAGE_SIDE) if truth is not None else None,
            "t2": quantize_bt(a2, MAX_IMAGE_SIDE),
        }
        if include_arrays
        else None,
        "metrics": {
            "model": _metrics(pred, truth) if truth is not None else None,
            "blend": _metrics(blend, truth) if truth is not None else None,
        },
        "stats": {
            "t1_pred": {k: stats.get(k) for k in ("bt_min", "bt_max", "bt_mean", "nan_fraction")}
        },
        "latency_ms": result["latency_ms"],
        "backend": pipeline.backend,
        "model_version": model_version(),
    }


def model_version() -> str:
    s = get_settings()
    return pipeline.model_version or f"{s.model_name}:{s.model_alias}"


def parse_center(value: str | None) -> tuple[int, int] | None:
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


def _coverage() -> dict[str, Any]:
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


def _list_frames(sensor: str, limit: int) -> dict[str, Any]:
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


@dataclass
class _Triplet:
    """Resolved indexed triplet, cropped: T0, T2, optional truth, and their times."""

    f0: Frame
    f2: Frame
    t1: datetime
    a0: np.ndarray
    a2: np.ndarray
    truth: np.ndarray | None
    crop: dict[str, Any]


def _resolve_triplet(req: IndexedInterpolateRequest) -> _Triplet:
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
    return _Triplet(f0, f2, f1.t if f1 is not None else t1, a0, a2, truth, crop)


def _interpolate_indexed(req: IndexedInterpolateRequest) -> dict[str, Any]:
    start = time.perf_counter()
    tr = _resolve_triplet(req)
    payload = interpolation_payload(req.sensor, tr.a0, tr.a2, tr.truth, req.include_arrays)
    return {
        "sensor": req.sensor,
        "source": "index",
        "t0": iso(tr.f0.t),
        "t1": iso(tr.t1),
        "t2": iso(tr.f2.t),
        "gap_min": req.gap_min,
        "crop": tr.crop,
        **payload,
        "total_ms": round((time.perf_counter() - start) * 1000, 1),
    }


def compact_time(t: datetime) -> str:
    """Filename-safe UTC stamp, e.g. 20260909T164500Z."""
    return corpus.parse_time(iso(t)).strftime("%Y%m%dT%H%M%SZ")


def _crop_attrs(crop: dict[str, Any]) -> dict[str, Any]:
    return {
        "crop_row": crop["row"],
        "crop_col": crop["col"],
        "crop_size": crop["size"],
        "frame_shape": "x".join(str(x) for x in crop["frame_shape"]),
    }


def _interpolate_export(req: IndexedInterpolateRequest) -> bytes:
    """The indexed interpolation as a CF NetCDF on the crop grid, packed for the cache."""
    from antara.data.netcdf import write_fields

    tr = _resolve_triplet(req)
    pred, _ = _synthesize(req.sensor, tr.a0, tr.a2)
    fields: dict[str, tuple[np.ndarray, str]] = {
        "t0": (tr.a0, f"observed brightness temperature at T0 ({iso(tr.f0.t)})"),
        "t1_pred": (pred, f"synthesized brightness temperature at T1 ({iso(tr.t1)})"),
    }
    if tr.truth is not None:
        fields["t1_truth"] = (tr.truth, f"observed brightness temperature at T1 ({iso(tr.t1)})")
    fields["t2"] = (tr.a2, f"observed brightness temperature at T2 ({iso(tr.f2.t)})")
    name = f"antara_{req.sensor}_{compact_time(tr.t1)}.nc"
    with tempfile.TemporaryDirectory(prefix="antara-export-") as tmp:
        path = write_fields(
            Path(tmp) / name,
            fields,
            req.sensor,
            title=f"Antara {req.sensor} interpolated frame",
            origin=(tr.crop["row"], tr.crop["col"]),
            attrs={
                "model_version": model_version(),
                "backend": pipeline.backend,
                "t0": iso(tr.f0.t),
                "t1": iso(tr.t1),
                "t2": iso(tr.f2.t),
                "gap_min": req.gap_min,
                **_crop_attrs(tr.crop),
            },
        )
        content = path.read_bytes()
    return cache.pack_attachment(name, "application/x-netcdf", content)


# ---------------------------------------------------------------------------
# Timeline (densified sequence) and its exports
# ---------------------------------------------------------------------------


@dataclass
class _Densified:
    """Frames are yielded one at a time by `frames()`; the rest fills in as they are."""

    sensor: str
    cfg: SensorConfig
    chosen: list[Frame]
    size: int
    center: tuple[int, int] | None
    crop: dict[str, Any] | None = None
    skipped: list[dict[str, Any]] = field(default_factory=list)
    model_ms: float = 0.0

    def frames(self) -> Iterator[tuple[datetime, Literal["native", "interpolated"], np.ndarray]]:
        """(t, kind, crop) in time order; only the previous native crop is kept alive."""
        prev: tuple[Frame, np.ndarray] | None = None
        for f in self.chosen:
            if self.crop is None:
                arr, self.crop = _crop(self.sensor, f, self.size, self.center)
            else:
                arr = _crop_at(self.sensor, f, self.crop)
            if prev is not None:
                f0, a0 = prev
                gap = (f.t - f0.t).total_seconds() / 60
                if abs(gap - self.cfg.cadence_min) <= self.cfg.tolerance_min:
                    pred, result = _synthesize(self.sensor, a0, arr)
                    self.model_ms += result["latency_ms"]
                    yield f0.t + (f.t - f0.t) / 2, "interpolated", pred
                else:
                    self.skipped.append(
                        {"t0": iso(f0.t), "t2": iso(f.t), "reason": f"gap {gap:.0f} min"}
                    )
            yield f.t, "native", arr
            prev = (f, arr)


def _densify(
    sensor: str, start: str | None, count: int, size: int, center: str | None
) -> _Densified:
    cfg = _config(sensor)
    _check_size(size)
    ctr = parse_center(center)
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
    return _Densified(sensor, cfg, chosen, size, ctr)


def _timeline(
    sensor: str, start: str | None, count: int, size: int, center: str | None
) -> dict[str, Any]:
    t_start = time.perf_counter()
    d = _densify(sensor, start, count, size, center)
    out = [{"t": iso(t), "kind": kind, "image": render_thermal(arr)} for t, kind, arr in d.frames()]
    return {
        "sensor": sensor,
        "cadence_min": corpus.minutes(d.cfg.cadence_min),
        "densified_cadence_min": corpus.minutes(d.cfg.cadence_min / 2),
        "crop": d.crop,
        "frames": out,
        "skipped_pairs": d.skipped,
        "latency_ms": round((time.perf_counter() - t_start) * 1000, 1),
        "model_ms": round(d.model_ms, 1),
        "backend": pipeline.backend,
        "model_version": model_version(),
    }


GIF_FRAME_MS = 500
_LABEL_NATIVE_RGB = (255, 255, 255)
_LABEL_INTERP_RGB = (70, 200, 255)
_LABEL_BG_RGB = (8, 4, 4)


def _gif_frame(arr: np.ndarray, t: datetime, kind: str) -> Any:
    """Thermal palette frame with its UTC time burned in; interpolated frames say so."""
    from PIL import ImageDraw, ImageFont

    img = palette_image(arr, max_side=MAX_IMAGE_SIDE)
    # GIF has no alpha here: palette slot 0 (NaN, off-disk space) stays black.
    draw = ImageDraw.Draw(img)
    try:  # Pillow >= 10.1 with FreeType: a scalable font, legible at any crop size
        font: Any = ImageFont.load_default(size=max(11, img.width // 30))
    except (TypeError, ImportError, OSError):
        font = ImageFont.load_default()
    label = corpus.parse_time(iso(t)).strftime("%Y-%m-%d %H:%M UTC")
    if kind == "interpolated":
        label += "  INTERPOLATED"
    _, _, x1, y1 = draw.textbbox((4, 4), label, font=font)
    draw.rectangle((0, 0, x1 + 4, y1 + 4), fill=nearest_palette_index("thermal", _LABEL_BG_RGB))
    colour = _LABEL_INTERP_RGB if kind == "interpolated" else _LABEL_NATIVE_RGB
    draw.text((4, 4), label, font=font, fill=nearest_palette_index("thermal", colour))
    if kind == "interpolated":
        # A border too, so the marker survives a thumbnail where the text does not.
        w, h = img.size
        draw.rectangle(
            (0, 0, w - 1, h - 1), outline=nearest_palette_index("thermal", colour), width=2
        )
    return img


def _timeline_export(
    sensor: str, format: str, start: str | None, count: int, size: int, center: str | None
) -> bytes:
    """The densified sequence as an animated GIF or a CF NetCDF, packed for the cache."""
    d = _densify(sensor, start, count, size, center)
    stamp = compact_time(d.chosen[0].t)
    if format == "gif":
        images = [_gif_frame(arr, t, kind) for t, kind, arr in d.frames()]
        buf = BytesIO()
        images[0].save(
            buf,
            format="GIF",
            save_all=True,
            append_images=images[1:],
            duration=GIF_FRAME_MS,
            loop=0,
            optimize=False,
        )
        return cache.pack_attachment(
            f"antara_{sensor}_{stamp}_timeline.gif", "image/gif", buf.getvalue()
        )

    from antara.data.netcdf import DensifiedNetCDF

    name = f"antara_{sensor}_{stamp}_timeline.nc"
    with tempfile.TemporaryDirectory(prefix="antara-export-") as tmp:
        writer: DensifiedNetCDF | None = None
        try:
            for t, kind, arr in d.frames():
                if writer is None:
                    assert d.crop is not None
                    writer = DensifiedNetCDF(
                        Path(tmp) / name,
                        (int(arr.shape[0]), int(arr.shape[1])),
                        sensor,
                        title=f"Antara {sensor} densified sequence",
                        origin=(d.crop["row"], d.crop["col"]),
                        attrs={
                            "model_version": model_version(),
                            "backend": pipeline.backend,
                            "cadence_min": d.cfg.cadence_min,
                            "densified_cadence_min": d.cfg.cadence_min / 2,
                            **_crop_attrs(d.crop),
                        },
                    )
                writer.append(t, arr, synthesized=kind == "interpolated")
        except BaseException:
            if writer is not None:
                writer.close(keep=False)
            raise
        assert writer is not None
        if d.skipped:
            writer._ds.skipped_pairs = "; ".join(
                f"{p['t0']}..{p['t2']} ({p['reason']})" for p in d.skipped
            )
        path = writer.close()
        content = path.read_bytes()
    return cache.pack_attachment(name, "application/x-netcdf", content)


# ---------------------------------------------------------------------------
# Routes, through the response cache
#
# Keys hold everything the answer depends on: request parameters, the served model version and
# the sensor's index.csv mtime (plus the data root, so two corpora never share entries).
# ---------------------------------------------------------------------------

CORPUS_TTL_S = 600
INFERENCE_TTL_S = 3600


def served_version() -> str:
    """What actually produced a prediction: the registry version, else the backend name."""
    return pipeline.model_version or pipeline.backend


def _data_key(*sensors: str) -> dict[str, Any]:
    return {
        "root": str(get_settings().data_root),
        "index_mtime": {s: corpus.index_mtime(s) for s in sensors},
    }


def _canonical_time(value: str | None) -> str | None:
    """Equivalent spellings of one instant share a cache entry; bad input stays as given."""
    if value is None:
        return None
    try:
        return iso(corpus.parse_time(value))
    except ValueError:
        return value


def _cached_attachment(
    request: Request | None, kind: str, params: dict[str, Any], compute: Any, private: bool
) -> Response:
    packed, key, status = cache.cached_body(kind, params, INFERENCE_TTL_S, compute)
    return cache.attachment_response(
        request, packed, key, cache.PRIVATE_LONG if private else None, status
    )


@router.get("/v1/corpus/coverage", response_model=None)
def coverage(request: Request) -> Response:
    names = corpus.sensors()
    return cache.json_response(
        request,
        "coverage",
        {"sensors": names, **_data_key(*names)},
        CORPUS_TTL_S,
        _coverage,
        cache.PUBLIC_SHORT,
    )


@router.get("/v1/frames/{sensor}", response_model=None)
def list_frames(
    request: Request, sensor: str, limit: int = Query(200, ge=1, le=MAX_FRAMES_LIMIT)
) -> Response:
    _config(sensor)
    return cache.json_response(
        request,
        "frames",
        {"sensor": sensor, "limit": limit, **_data_key(sensor)},
        CORPUS_TTL_S,
        lambda: _list_frames(sensor, limit),
        cache.PUBLIC_SHORT,
    )


def _indexed_key(req: IndexedInterpolateRequest) -> dict[str, Any]:
    return {
        **req.model_dump(),
        "t0": _canonical_time(req.t0),
        "model": served_version(),
        **_data_key(req.sensor),
    }


@router.post("/v1/interpolate/indexed", response_model=None)
def interpolate_indexed(req: IndexedInterpolateRequest) -> Response:
    _config(req.sensor)
    return cache.json_response(
        None, "interpolate", _indexed_key(req), INFERENCE_TTL_S, lambda: _interpolate_indexed(req)
    )


@router.post(
    "/v1/interpolate/export",
    response_class=Response,
    responses={200: {"content": {"application/x-netcdf": {}}}},
)
def interpolate_export(req: IndexedInterpolateRequest) -> Response:
    """The indexed interpolation as a CF NetCDF on the crop grid."""
    _config(req.sensor)
    return _cached_attachment(
        None, "export_nc", _indexed_key(req), lambda: _interpolate_export(req), private=False
    )


def _timeline_key(
    sensor: str, start: str | None, count: int, size: int, center: str | None
) -> dict[str, Any]:
    return {
        "sensor": sensor,
        "start": _canonical_time(start),
        "count": count,
        "size": size,
        "center": center,
        "model": served_version(),
        **_data_key(sensor),
    }


@router.get("/v1/timeline/{sensor}", response_model=None)
def timeline(
    request: Request,
    sensor: str,
    start: str | None = None,
    count: int = Query(6, ge=2, le=MAX_TIMELINE_COUNT),
    size: int = DEFAULT_TIMELINE_CROP,
    center: str | None = None,
) -> Response:
    _config(sensor)
    return cache.json_response(
        request,
        "timeline",
        _timeline_key(sensor, start, count, size, center),
        INFERENCE_TTL_S,
        lambda: _timeline(sensor, start, count, size, center),
        cache.PRIVATE_LONG,
        etag_from_body=False,
    )


@router.get(
    "/v1/timeline/{sensor}/export",
    response_class=Response,
    responses={200: {"content": {"image/gif": {}, "application/x-netcdf": {}}}},
)
def timeline_export(
    request: Request,
    sensor: str,
    format: Literal["gif", "nc"] = "gif",
    start: str | None = None,
    count: int = Query(6, ge=2, le=MAX_TIMELINE_COUNT),
    size: int = DEFAULT_TIMELINE_CROP,
    center: str | None = None,
) -> Response:
    """The densified sequence as an animated GIF or a CF NetCDF with a `synthesized` flag."""
    _config(sensor)
    return _cached_attachment(
        request,
        f"export_{format}",
        {**_timeline_key(sensor, start, count, size, center), "format": format},
        lambda: _timeline_export(sensor, format, start, count, size, center),
        private=True,
    )
