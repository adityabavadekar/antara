from __future__ import annotations

import logging
import os
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from io import BytesIO
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from prometheus_client import Counter
from prometheus_fastapi_instrumentator import Instrumentator
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from antara import __version__
from antara.config import BT_PHYSICAL_MAX_K, BT_PHYSICAL_MIN_K, get_params, get_settings
from antara.serving import metrics
from antara.serving.inference import (
    array_to_b64,
    b64_to_array,
    pipeline,
)

log = logging.getLogger(__name__)


PIXEL_ANOMALY_COUNTER = Counter(
    "invalid_bt_pixel_count",
    "Number of pixels outside the 150-350K valid brightness temperature range",
    ["sensor"],
)


class DensifyPairRequest(BaseModel):
    """Payload for two-frame temporal interpolation."""

    t0: list[list[float]] | None = Field(default=None, description="2D array for T0 in Kelvin")
    t2: list[list[float]] | None = Field(default=None, description="2D array for T2 in Kelvin")
    t0_b64: str | None = Field(default=None, description="Base64-encoded float32 bytes for T0")
    t2_b64: str | None = Field(default=None, description="Base64-encoded float32 bytes for T2")
    shape: list[int] | None = Field(
        default=None, description="[height, width] required when using base64 inputs"
    )
    t1_target: list[list[float]] | None = Field(
        default=None, description="Optional ground truth T1 for evaluation"
    )
    t1_target_b64: str | None = Field(default=None, description="Base64-encoded ground truth T1")
    time_step: float = Field(
        default=0.5, ge=0.01, le=0.99, description="Normalized interpolation time in (0, 1)"
    )
    gap_min: int | None = Field(
        default=None, ge=1, description="Physical scan gap in minutes (e.g., 20, 40, 60)"
    )
    t0_timestamp: datetime | None = Field(default=None, description="UTC timestamp for T0")
    t2_timestamp: datetime | None = Field(default=None, description="UTC timestamp for T2")
    sensor: str | None = Field(
        default=None, description="Sensor name (e.g., goes19, himawari9, insat3ds, insat3dr)"
    )


class DensifySeriesRequest(BaseModel):
    """Payload for multi-frame sequence densification."""

    frames: list[list[list[float]]] | None = Field(
        default=None, description="List of 2D frames in Kelvin"
    )
    frames_b64: list[str] | None = Field(
        default=None, description="List of base64-encoded float32 frames"
    )
    shape: list[int] | None = Field(
        default=None, description="[height, width] required when using base64 inputs"
    )
    timestamps: list[datetime] | None = Field(
        default=None, description="UTC timestamps for the input frames"
    )
    sensor: str = Field(default="insat3ds", description="Satellite sensor identifier")
    export_netcdf: bool = Field(
        default=False, description="Whether to export CF-compliant NetCDF (.nc)"
    )
    output_path: str | None = Field(default=None, description="Optional NetCDF output path")
    index_path: str | None = Field(default=None, description="Index.csv used for frame lookup")


def _resolve_array(
    direct: list[list[float]] | None,
    b64: str | None,
    shape: list[int] | None,
    name: str,
) -> np.ndarray:
    if direct is not None:
        arr = np.asarray(direct, dtype=np.float32)
        if arr.ndim != 2:
            raise HTTPException(
                status_code=422, detail=f"'{name}' must be a 2D array, got shape {arr.shape}"
            )
        return arr
    if b64 is not None:
        if not shape or len(shape) != 2:
            raise HTTPException(
                status_code=422, detail=f"'shape' [height, width] is required for base64 '{name}'"
            )
        try:
            return b64_to_array(b64, (shape[0], shape[1]))
        except Exception as exc:
            raise HTTPException(
                status_code=422, detail=f"Failed to decode base64 for '{name}': {exc}"
            ) from exc
    raise HTTPException(status_code=422, detail=f"Either '{name}' or '{name}_b64' must be provided")


def _validate_bt_input(arr: np.ndarray, name: str) -> None:
    if np.isinf(arr).any():
        raise HTTPException(status_code=422, detail=f"'{name}' contains infinite values")
    finite_values = arr[np.isfinite(arr)]
    if finite_values.size == 0:
        raise HTTPException(status_code=422, detail=f"'{name}' contains no finite BT values")
    if (
        float(np.min(finite_values)) < BT_PHYSICAL_MIN_K
        or float(np.max(finite_values)) > BT_PHYSICAL_MAX_K
    ):
        raise HTTPException(
            status_code=422,
            detail=(
                f"'{name}' BT values must be within {BT_PHYSICAL_MIN_K:.0f}-{BT_PHYSICAL_MAX_K:.0f} K"
            ),
        )


def _resolve_gap_min(req: DensifyPairRequest) -> int | None:
    if (req.t0_timestamp is None) != (req.t2_timestamp is None):
        raise HTTPException(
            status_code=422,
            detail="Both 't0_timestamp' and 't2_timestamp' are required together",
        )
    if req.t0_timestamp is None or req.t2_timestamp is None:
        return req.gap_min

    delta_minutes = (req.t2_timestamp - req.t0_timestamp).total_seconds() / 60.0
    if delta_minutes <= 0:
        raise HTTPException(status_code=422, detail="'t2_timestamp' must be after 't0_timestamp'")
    if delta_minutes != int(delta_minutes):
        raise HTTPException(
            status_code=422, detail="Frame timestamps must be an integer number of minutes apart"
        )

    resolved_gap = int(delta_minutes)
    if req.gap_min is not None and req.gap_min != resolved_gap:
        raise HTTPException(
            status_code=422,
            detail=f"'gap_min' {req.gap_min} does not match timestamp gap {resolved_gap}",
        )
    return resolved_gap


def _warm_drift_references() -> None:
    """Build drift references off the request path; the first GOES check otherwise takes ~10 s."""
    from antara.serving import routes_ops

    params = get_params()
    for sensor in params["data"]["sensors"]:
        try:
            routes_ops.index_reference(sensor)
            routes_ops.histogram_reference(sensor, int(params["monitor"]["histogram_bins"]))
        except Exception as err:
            log.warning("Drift reference for %s not built: %s", sensor, err)


def _warm_nowcast() -> None:
    """Densify every named region once, so the storm watch and its regions open from cache."""
    from antara.serving import routes_corpus, routes_ops

    try:
        routes_ops._model_info()
    except Exception as err:
        log.warning("Model info warm-up failed: %s", err)
    try:
        routes_corpus.nowcast_regions_data(os.getenv("ANTARA_WARM_NOWCAST_SENSOR", "insat3ds"))
    except Exception as err:
        log.warning("Nowcast warm-up failed: %s", err)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Opt-in: warming decodes full-disk frames, which a memory-tight host may prefer to defer.
    if os.getenv("ANTARA_WARM_DRIFT") == "1":
        threading.Thread(target=_warm_drift_references, name="drift-warmup", daemon=True).start()
    if os.getenv("ANTARA_WARM_NOWCAST", "1") == "1":
        threading.Thread(target=_warm_nowcast, name="nowcast-warmup", daemon=True).start()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        lifespan=_lifespan,
        title="Antara API",
        version=__version__,
        summary="Temporal densification of geostationary thermal-infrared imagery",
    )

    from antara.serving import auth

    if auth.enabled():
        auth._secret()  # fail at startup on a short secret, not on the first request
    else:
        log.warning("ANTARA_JWT_SECRET is not set: the API is open to anyone")

    # Registered before CORS so CORS wraps it and a 401 still carries CORS headers.
    @app.middleware("http")
    async def require_token(request: Request, call_next):
        if (
            not auth.enabled()
            or request.method == "OPTIONS"
            or request.url.path in auth.PUBLIC_PATHS
        ):
            return await call_next(request)
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            return JSONResponse(
                {"detail": "sign in required"}, 401, headers={"WWW-Authenticate": "Bearer"}
            )
        try:
            request.state.user = (await run_in_threadpool(auth.verify_token, token.strip())).email
        except auth.AuthError as exc:
            return JSONResponse(
                {"detail": str(exc)},
                401,
                headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
            )
        return await call_next(request)

    # Unset ANTARA_CORS_ORIGIN_REGEX allows any origin (local dev). Tokens travel in the
    # Authorization header, never cookies, so no credentials.
    origin_regex = os.getenv("ANTARA_CORS_ORIGIN_REGEX")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[] if origin_regex else ["*"],
        allow_origin_regex=origin_regex,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["*"],
        expose_headers=["X-Run-Id"],
    )

    from antara.serving.routes_config import router as config_router
    from antara.serving.routes_corpus import router as corpus_router
    from antara.serving.routes_ops import router as ops_router
    from antara.serving.routes_platform import router as platform_router
    from antara.serving.routes_upload import router as upload_router

    app.include_router(auth.router)
    from antara.serving import runs

    app.include_router(runs.router)
    from antara.serving import insights

    app.include_router(insights.router)
    app.include_router(corpus_router)
    app.include_router(upload_router)
    app.include_router(ops_router)
    app.include_router(platform_router)
    app.include_router(config_router)

    @app.get("/health")
    def health() -> dict[str, object]:
        """Health check reporting system status, model state, and baseline latency."""
        return {
            "status": "ok",
            "version": __version__,
            "model_loaded": True,
            "model_alias": settings.model_alias,
            "model_version": pipeline.model_version,
            "backend": pipeline.backend,
            "device": pipeline.device_name,
            "latency_baseline_ms": pipeline.latency_baseline_ms,
        }

    @app.post("/v1/densify/pair")
    @app.post("/interpolate")
    def densify_pair(req: DensifyPairRequest) -> dict[str, Any]:
        """Synthesize intermediate thermal-IR frame between T0 and T2."""
        arr_t0 = _resolve_array(req.t0, req.t0_b64, req.shape, "t0")
        arr_t2 = _resolve_array(req.t2, req.t2_b64, req.shape, "t2")
        _validate_bt_input(arr_t0, "t0")
        _validate_bt_input(arr_t2, "t2")
        resolved_gap = _resolve_gap_min(req)

        if arr_t0.shape != arr_t2.shape:
            raise HTTPException(
                status_code=422,
                detail=f"Shape mismatch: T0 {arr_t0.shape} vs T2 {arr_t2.shape}",
            )

        sensor_label = req.sensor or "unknown"
        invalid_t0 = int(np.sum((arr_t0 < 150) | (arr_t0 > 350)))
        invalid_t2 = int(np.sum((arr_t2 < 150) | (arr_t2 > 350)))
        PIXEL_ANOMALY_COUNTER.labels(sensor=sensor_label).inc(invalid_t0 + invalid_t2)

        target: np.ndarray | None = None
        if req.t1_target is not None or req.t1_target_b64 is not None:
            target = _resolve_array(req.t1_target, req.t1_target_b64, req.shape, "t1_target")
            if target.shape != arr_t0.shape:
                raise HTTPException(
                    status_code=422,
                    detail=f"Target shape mismatch: target {target.shape} vs T0 {arr_t0.shape}",
                )

        try:
            result = pipeline.synthesize(
                t0=arr_t0,
                t2=arr_t2,
                time_step=req.time_step,
                target=target,
            )
            result["sensor"] = req.sensor
            result["gap_min"] = resolved_gap
            result["model_version"] = (
                pipeline.model_version or f"{settings.model_name}:{settings.model_alias}"
            )
            return result
        except Exception as exc:
            log.exception("Pair synthesis error")
            raise HTTPException(status_code=500, detail=f"Synthesis failed: {exc}") from exc

    @app.post("/batch/densify")
    @app.post("/v1/densify/series")
    def densify_series_skeleton(req: DensifySeriesRequest, request: Request) -> dict[str, Any]:
        """Densify consecutive 30-minute frames to a 15-minute sequence."""
        strict_batch = request.url.path == "/batch/densify"
        if req.frames is None and req.frames_b64 is None and req.index_path is None:
            if strict_batch:
                raise HTTPException(
                    status_code=422,
                    detail="'frames', 'frames_b64', or 'index_path' is required for a 24-hour batch",
                )
            return {
                "status": "skeleton",
                "message": "Sequence densification endpoint planned. Awaiting batch worker integration.",
                "sensor": req.sensor,
                "requested_export_netcdf": req.export_netcdf,
            }
        if req.index_path is not None and (req.frames is not None or req.frames_b64 is not None):
            raise HTTPException(
                status_code=422, detail="Use either inline frames or 'index_path', not both"
            )
        timestamps = req.timestamps
        if timestamps is None and req.index_path is not None:
            from antara.data.ingest import read_index

            index_file = Path(req.index_path)
            indexed_rows = [
                row
                for row in read_index(index_file).values()
                if row.get("sensor") == req.sensor and row.get("timestamp")
            ]
            indexed_rows.sort(key=lambda row: row["timestamp"])
            timestamps = [datetime.fromisoformat(row["timestamp"]) for row in indexed_rows]
        if timestamps is None:
            raise HTTPException(
                status_code=422, detail="'timestamps' are required for inline frames"
            )
        requested_count = len(req.frames or req.frames_b64 or timestamps)
        if len(timestamps) != requested_count:
            raise HTTPException(
                status_code=422, detail="'timestamps' must match the input frame count"
            )
        if len(timestamps) < 2:
            raise HTTPException(status_code=422, detail="At least two input frames are required")
        if strict_batch:
            if req.sensor not in {"insat3ds", "insat3dr"}:
                raise HTTPException(
                    status_code=422, detail="'/batch/densify' accepts INSAT sensors only"
                )
            if len(timestamps) != 49:
                raise HTTPException(
                    status_code=422,
                    detail="A 24-hour 30-minute batch requires exactly 49 input frames",
                )
            span_minutes = (timestamps[-1] - timestamps[0]).total_seconds() / 60.0
            if span_minutes != 1440.0:
                raise HTTPException(
                    status_code=422,
                    detail="Input timestamps must span exactly 24 hours",
                )

        frames: list[np.ndarray] = []
        if req.index_path is not None:
            from antara.data.ingest import load_frame, read_index

            index_file = Path(req.index_path)
            rows = read_index(index_file)
            by_timestamp = {
                datetime.fromisoformat(row["timestamp"]): row
                for row in rows.values()
                if row.get("sensor") == req.sensor and row.get("timestamp")
            }
            for timestamp in timestamps:
                row = by_timestamp.get(timestamp)
                if row is None:
                    raise HTTPException(
                        status_code=422,
                        detail=f"No indexed frame for {req.sensor} at {timestamp.isoformat()}",
                    )
                frames.append(load_frame(index_file.parent / row["path"]))
        elif req.frames is not None:
            frames = [
                _resolve_array(frame, None, None, f"frames[{i}]")
                for i, frame in enumerate(req.frames)
            ]
        else:
            if not req.shape or len(req.shape) != 2:
                raise HTTPException(status_code=422, detail="'shape' is required for base64 frames")
            frames = [
                _resolve_array(None, encoded, req.shape, f"frames_b64[{i}]")
                for i, encoded in enumerate(req.frames_b64 or [])
            ]

        first_shape = frames[0].shape
        if any(frame.shape != first_shape for frame in frames[1:]):
            raise HTTPException(status_code=422, detail="All input frames must have the same shape")
        for i, frame in enumerate(frames):
            _validate_bt_input(frame, f"frames[{i}]")

        input_gaps = [
            (later - earlier).total_seconds() / 60.0 for earlier, later in pairwise(timestamps)
        ]
        if any(gap != 30.0 for gap in input_gaps):
            raise HTTPException(
                status_code=422, detail="Input timestamps must be consecutive at 30-minute cadence"
            )

        output_frames: list[np.ndarray] = [frames[0]]
        output_timestamps: list[datetime] = [timestamps[0]]
        for index, (left, right) in enumerate(pairwise(frames)):
            result = pipeline.synthesize(left, right, time_step=0.5)
            output_frames.append(b64_to_array(result["synthesized"]["b64"], first_shape))
            output_frames.append(right)
            output_timestamps.extend(
                [
                    timestamps[index] + (timestamps[index + 1] - timestamps[index]) / 2,
                    timestamps[index + 1],
                ]
            )

        response: dict[str, Any] = {
            "status": "ok",
            "sensor": req.sensor,
            "frame_count": len(output_frames),
            "cadence_min": 15,
            "requested_gap_min": 30,
            "timestamps": output_timestamps,
            "frames_b64": [array_to_b64(frame) for frame in output_frames],
            "shape": list(first_shape),
            "model_version": pipeline.model_version
            or f"{settings.model_name}:{settings.model_alias}",
        }
        if req.export_netcdf or strict_batch:
            from antara.data.netcdf import DensifiedNetCDF

            destination = (
                Path(req.output_path)
                if req.output_path
                else settings.outputs_root
                / (f"{req.sensor}_{output_timestamps[0].strftime('%Y%m%dT%H%M%SZ')}_15min.nc")
            )
            with DensifiedNetCDF(
                destination,
                (int(first_shape[0]), int(first_shape[1])),
                req.sensor,
                title="Antara INSAT brightness-temperature temporal densification",
                attrs={"model_version": response["model_version"]},
            ) as writer:
                for i, (timestamp, frame) in enumerate(
                    zip(output_timestamps, output_frames, strict=True)
                ):
                    # Inputs sit at even positions, synthesized middles at odd ones.
                    writer.append(timestamp, frame, synthesized=i % 2 == 1)
            response["netcdf_path"] = str(destination)
            if strict_batch:
                response.pop("frames_b64")
        return response

    @app.get("/v1/visualize/preview", response_model=None)
    @app.get("/preview/animation", response_model=None)
    def visualize_preview_skeleton(
        sensor: str = "insat3ds",
        index_path: str | None = None,
        limit: int = 3,
        format: str = "gif",
    ) -> dict[str, Any] | StreamingResponse:
        """Render indexed frames as a GIF or PNG preview."""
        if index_path is not None:
            from antara.data.ingest import load_frame, read_index

            if limit < 1 or limit > 60:
                raise HTTPException(status_code=422, detail="'limit' must be between 1 and 60")
            if format not in {"gif", "png"}:
                raise HTTPException(status_code=422, detail="'format' must be 'gif' or 'png'")
            index_file = Path(index_path)
            rows = [
                row
                for row in read_index(index_file).values()
                if row.get("sensor") == sensor and row.get("timestamp")
            ]
            rows.sort(key=lambda row: row["timestamp"])
            if not rows:
                raise HTTPException(status_code=404, detail=f"No indexed frames found for {sensor}")

            from PIL import Image

            images: list[Image.Image] = []
            for row in rows[:limit]:
                frame = load_frame(index_file.parent / row["path"])
                finite = np.isfinite(frame)
                normalized = np.zeros(frame.shape, dtype=np.uint8)
                normalized[finite] = np.clip(
                    (frame[finite] - BT_PHYSICAL_MIN_K)
                    / (BT_PHYSICAL_MAX_K - BT_PHYSICAL_MIN_K)
                    * 255.0,
                    0,
                    255,
                ).astype(np.uint8)
                images.append(Image.fromarray(normalized, mode="L"))

            payload = BytesIO()
            if format == "gif":
                images[0].save(
                    payload,
                    format="GIF",
                    save_all=True,
                    append_images=images[1:],
                    duration=500,
                    loop=0,
                )
            else:
                images[0].save(payload, format="PNG")
            payload.seek(0)
            return StreamingResponse(payload, media_type=f"image/{format}")
        return {
            "status": "skeleton",
            "message": "Visual preview stream endpoint planned.",
            "sensor": sensor,
        }

    @app.get("/v1/explain/attribution")
    def explain_attribution() -> dict[str, Any]:
        """Which scene conditions lower SSIM: SHAP importance and LIME worst cases."""
        from antara.serving import registry

        return registry.explanation()

    return app


app = create_app()

Instrumentator().instrument(app).expose(app)
metrics.register_collectors()
