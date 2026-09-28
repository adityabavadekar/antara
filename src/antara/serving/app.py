"""Antara Serving API: temporal densification of geostationary thermal-infrared imagery.

Implemented:
- GET  /health: Operational health, model backend status, and latency baseline.
- POST /v1/densify/pair: Core temporal frame synthesis between T0 and T2 (also aliased as /interpolate).

Endpoint Skeletons:
- POST /v1/densify/series: Skeleton for multi-frame 24h batch densification.
- GET  /v1/visualize/preview: Skeleton for visual loop and frame animation previews.
- GET  /v1/model/info: Skeleton for model card, architecture, and lineage parameters.
"""

from __future__ import annotations

import logging
from datetime import datetime
from io import BytesIO
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from prometheus_client import Counter, Histogram
from prometheus_fastapi_instrumentator import Instrumentator
from pydantic import BaseModel, Field

from antara import __version__
from antara.config import BT_PHYSICAL_MAX_K, BT_PHYSICAL_MIN_K, get_settings
from antara.serving.inference import (
    DEFAULT_NORM_MAX_K,
    DEFAULT_NORM_MIN_K,
    array_to_b64,
    b64_to_array,
    pipeline,
)

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Global Prometheus Metrics
# ---------------------------------------------------------------------------

PIXEL_ANOMALY_COUNTER = Counter(
    "invalid_bt_pixel_count",
    "Number of pixels outside the 150-350K valid brightness temperature range",
    ["sensor"],
)
INFERENCE_LATENCY = Histogram(
    "inference_latency_seconds", "Time taken to synthesize the middle frame", ["model_version"]
)


# ---------------------------------------------------------------------------
# Request Schemas
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Application Factory
# ---------------------------------------------------------------------------


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Antara API",
        version=__version__,
        summary="Temporal densification of geostationary thermal-infrared imagery",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # -----------------------------------------------------------------------
    # Implemented Endpoints
    # -----------------------------------------------------------------------

    @app.get("/health")
    def health() -> dict[str, object]:
        """Health check reporting system status, model state, and baseline latency."""
        return {
            "status": "ok",
            "version": __version__,
            "model_loaded": True,
            "model_alias": settings.model_alias,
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

        # --- PROMETHEUS TRACKING ---
        # Track anomalous pixels directly from NumPy arrays before inference
        sensor_label = req.sensor or "unknown"
        invalid_t0 = int(np.sum((arr_t0 < 150) | (arr_t0 > 350)))
        invalid_t2 = int(np.sum((arr_t2 < 150) | (arr_t2 > 350)))
        PIXEL_ANOMALY_COUNTER.labels(sensor=sensor_label).inc(invalid_t0 + invalid_t2)
        # ---------------------------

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
            result["model_version"] = f"{settings.model_name}:{settings.model_alias}"
            return result
        except Exception as exc:
            log.exception("Pair synthesis error")
            raise HTTPException(status_code=500, detail=f"Synthesis failed: {exc}") from exc

    # -----------------------------------------------------------------------
    # Skeleton Endpoints (Stubs for planned pipeline capabilities)
    # -----------------------------------------------------------------------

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
            "model_version": f"{settings.model_name}:{settings.model_alias}",
        }
        if req.export_netcdf or strict_batch:
            import xarray as xr

            destination = (
                Path(req.output_path)
                if req.output_path
                else settings.outputs_root
                / (f"{req.sensor}_{output_timestamps[0].strftime('%Y%m%dT%H%M%SZ')}_15min.nc")
            )
            destination.parent.mkdir(parents=True, exist_ok=True)
            dataset = xr.Dataset(
                {
                    "brightness_temperature": (
                        ("time", "y", "x"),
                        np.stack(output_frames),
                        {"standard_name": "brightness_temperature", "units": "K"},
                    )
                },
                coords={
                    "time": [timestamp.replace(tzinfo=None) for timestamp in output_timestamps],
                    "y": ("y", np.arange(first_shape[0]), {"axis": "Y", "units": "1"}),
                    "x": ("x", np.arange(first_shape[1]), {"axis": "X", "units": "1"}),
                },
                attrs={
                    "Conventions": "CF-1.10",
                    "featureType": "timeSeries",
                    "title": "Antara INSAT brightness-temperature temporal densification",
                    "sensor": req.sensor,
                },
            )
            dataset.to_netcdf(destination)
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

    @app.get("/v1/model/info")
    def model_info_skeleton() -> dict[str, Any]:
        """Skeleton for model card, lineage parameters, and registry state."""
        return {
            "status": "skeleton",
            "model_name": settings.model_name,
            "model_alias": settings.model_alias,
            "backend": pipeline.backend,
            "device": pipeline.device_name,
            "latency_baseline_ms": pipeline.latency_baseline_ms,
            "physical_range_k": [BT_PHYSICAL_MIN_K, BT_PHYSICAL_MAX_K],
            "default_norm_k": [DEFAULT_NORM_MIN_K, DEFAULT_NORM_MAX_K],
            "supported_sensors": ["goes19", "himawari9", "insat3ds", "insat3dr"],
        }

    @app.post("/v1/evaluate")
    def evaluate_skeleton() -> dict[str, Any]:
        """// TODO: Evaluate candidate checkpoint against holdout window and compute per-gap metrics."""
        return {
            "status": "todo",
            "message": "Evaluation endpoint planned. Needs validation dataset loader.",
        }

    @app.post("/v1/drift/check")
    def drift_check_skeleton() -> dict[str, Any]:
        """// TODO: Statistical drift detection on inference payload distributions."""
        return {
            "status": "todo",
            "message": "Drift monitoring endpoint planned. Awaiting baseline stats hook.",
        }

    @app.get("/v1/corpus/coverage")
    def corpus_coverage_skeleton() -> dict[str, Any]:
        """// TODO: Return detailed temporal coverage and gap lists for frontend corpus page."""
        return {
            "status": "todo",
            "message": "Corpus coverage endpoint planned. Reads local index.csv tables.",
        }

    @app.get("/v1/explain/attribution")
    def explain_attribution_skeleton() -> dict[str, Any]:
        """// TODO: SHAP attribution over physical scene statistics."""
        return {
            "status": "todo",
            "message": "Explainability endpoint planned. Will connect src/antara/explain.py.",
        }

    return app


app = create_app()

# Instrument and expose the /metrics endpoint at the very end
Instrumentator().instrument(app).expose(app)
