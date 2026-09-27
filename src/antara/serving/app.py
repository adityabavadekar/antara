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
from typing import Any

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from prometheus_fastapi_instrumentator import Instrumentator
from prometheus_client import Counter, Histogram

from antara import __version__
from antara.config import BT_PHYSICAL_MAX_K, BT_PHYSICAL_MIN_K, get_settings
from antara.serving.inference import (
    DEFAULT_NORM_MAX_K,
    DEFAULT_NORM_MIN_K,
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
    ["sensor"]
)
INFERENCE_LATENCY = Histogram(
    "inference_latency_seconds",
    "Time taken to synthesize the middle frame",
    ["model_version"]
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
        default=None, description="Physical scan gap in minutes (e.g., 20, 30, 60)"
    )
    sensor: str | None = Field(
        default=None, description="Sensor name (e.g., goes19, himawari9, insat3ds, insat3dr)"
    )


class DensifySeriesRequest(BaseModel):
    """Skeleton schema for multi-frame time series densification."""

    frames: list[list[list[float]]] | None = Field(
        default=None, description="List of 2D frames in Kelvin"
    )
    frames_b64: list[str] | None = Field(
        default=None, description="List of base64-encoded float32 frames"
    )
    shape: list[int] | None = Field(
        default=None, description="[height, width] required when using base64 inputs"
    )
    sensor: str = Field(default="insat3ds", description="Satellite sensor identifier")
    export_netcdf: bool = Field(
        default=False, description="Whether to export CF-compliant NetCDF (.nc)"
    )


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
            result["gap_min"] = req.gap_min
            return result
        except Exception as exc:
            log.exception("Pair synthesis error")
            raise HTTPException(status_code=500, detail=f"Synthesis failed: {exc}") from exc

    # -----------------------------------------------------------------------
    # Skeleton Endpoints (Stubs for planned pipeline capabilities)
    # -----------------------------------------------------------------------

    @app.post("/v1/densify/series")
    def densify_series_skeleton(req: DensifySeriesRequest) -> dict[str, Any]:
        """Skeleton for batch 24h multi-frame sequence densification."""
        return {
            "status": "skeleton",
            "message": "Sequence densification endpoint planned. Awaiting batch worker integration.",
            "sensor": req.sensor,
            "requested_export_netcdf": req.export_netcdf,
        }

    @app.get("/v1/visualize/preview")
    def visualize_preview_skeleton(sensor: str = "insat3ds") -> dict[str, Any]:
        """Skeleton for multi-frame animation preview."""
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
