"""Production-grade inference pipeline for Antara thermal-IR frame interpolation.

Designed to be zero-change when moving from baseline to trained neural checkpoints:
- Clean Model abstraction (ModelInterface) with PyTorch tensor contract:
    input:  (B, 1, H, W) in normalized [0, 1] range
    output: (B, 1, H, W) in normalized [0, 1] range
- Automatic checkpoint discovery (checks `checkpoints/champion.pt` or configured path).
- High-performance MotionFlowInterpolator baseline used when no checkpoint exists.
- Robust pre/post-processing:
    * Handles NaN / off-disk masks without numerical corruption.
    * Physical Kelvin bounds validation and clamping (150 - 350 K).
    * Dynamic normalization to [0, 1] and physical denormalization.
    * Real-time metrics calculation (SSIM, PSNR, Kelvin MAE) against ground truth.
"""

from __future__ import annotations

import base64
import logging
import os
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import torch
import torch.nn as nn
from prometheus_client import Histogram
from skimage.metrics import peak_signal_noise_ratio, structural_similarity

from antara.config import BT_PHYSICAL_MAX_K, BT_PHYSICAL_MIN_K

log = logging.getLogger(__name__)

INFERENCE_LATENCY = Histogram(
    "inference_latency_seconds",
    "Model time to synthesize one middle frame",
    ["model_version"],
    buckets=(0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

DEFAULT_NORM_MIN_K = 180.0
DEFAULT_NORM_MAX_K = 330.0


# ---------------------------------------------------------------------------
# Utility Functions
# ---------------------------------------------------------------------------


def array_to_b64(arr: np.ndarray) -> str:
    """Encode float32 array bytes to base64 string."""
    contiguous = np.ascontiguousarray(arr, dtype=np.float32)
    return base64.b64encode(contiguous.tobytes()).decode("ascii")


def b64_to_array(b64_str: str, shape: tuple[int, int]) -> np.ndarray:
    """Decode base64 string back to 2D float32 array."""
    raw_bytes = base64.b64decode(b64_str)
    return np.frombuffer(raw_bytes, dtype=np.float32).reshape(shape)


def clean_and_validate_bt(arr: np.ndarray) -> np.ndarray:
    """Validate 2D array and ensure temperatures are in physical bounds."""
    out = np.asarray(arr, dtype=np.float32)
    while out.ndim > 2:
        out = out.squeeze(0)
    if out.ndim != 2:
        raise ValueError(f"Expected 2D array, got shape {out.shape}")

    finite_vals = out[np.isfinite(out)]
    if len(finite_vals) > 0 and np.mean(finite_vals) < 2.0:
        # Pre-normalized [0, 1] array; scale to Kelvin
        out = out * (DEFAULT_NORM_MAX_K - DEFAULT_NORM_MIN_K) + DEFAULT_NORM_MIN_K

    if len(finite_vals) > 0 and (
        np.nanmin(finite_vals) < BT_PHYSICAL_MIN_K - 30.0
        or np.nanmax(finite_vals) > BT_PHYSICAL_MAX_K + 30.0
    ):
        log.warning(
            "Input BT values [%.1f, %.1f] exceed physical envelope [%.1f, %.1f]",
            float(np.nanmin(finite_vals)),
            float(np.nanmax(finite_vals)),
            BT_PHYSICAL_MIN_K,
            BT_PHYSICAL_MAX_K,
        )
    return out


def compute_metrics(pred: np.ndarray, target: np.ndarray) -> dict[str, float]:
    """Compute SSIM, PSNR, and L1 MAE (in Kelvin) against ground truth."""
    if pred.shape != target.shape:
        raise ValueError(f"Shape mismatch: {pred.shape} vs {target.shape}")

    mask = np.isfinite(pred) & np.isfinite(target)
    if not np.any(mask):
        return {"ssim": 0.0, "psnr": 0.0, "l1_kelvin": 0.0, "max_error_kelvin": 0.0}

    p_clean = pred.copy()
    t_clean = target.copy()
    p_clean[~mask] = DEFAULT_NORM_MIN_K
    t_clean[~mask] = DEFAULT_NORM_MIN_K

    diff = np.abs(p_clean[mask] - t_clean[mask])
    l1 = float(np.mean(diff))
    max_err = float(np.max(diff))

    data_range = float(DEFAULT_NORM_MAX_K - DEFAULT_NORM_MIN_K)
    p_norm = np.clip((p_clean - DEFAULT_NORM_MIN_K) / data_range, 0.0, 1.0)
    t_norm = np.clip((t_clean - DEFAULT_NORM_MIN_K) / data_range, 0.0, 1.0)

    try:
        val_ssim = float(structural_similarity(p_norm, t_norm, data_range=1.0))
        val_psnr = float(peak_signal_noise_ratio(p_norm, t_norm, data_range=1.0))
        if np.isinf(val_psnr):
            val_psnr = 99.0
    except Exception as err:
        log.debug("Metric computation error: %s", err)
        val_ssim, val_psnr = 0.0, 0.0

    return {
        "ssim": round(val_ssim, 4),
        "psnr": round(val_psnr, 2),
        "l1_kelvin": round(l1, 3),
        "max_error_kelvin": round(max_err, 2),
    }


# ---------------------------------------------------------------------------
# Baseline Model (PyTorch nn.Module contract)
# ---------------------------------------------------------------------------


class MotionFlowInterpolator(nn.Module):
    """Production-grade baseline interpolator.

    Implements the standard forward signature expected of all Antara interpolator models:
        forward(x0: Tensor, x2: Tensor, time_step: float) -> Tensor
    where x0, x2 are normalized (B, 1, H, W) tensors in [0, 1].
    """

    def __init__(self) -> None:
        super().__init__()

    def forward(self, x0: torch.Tensor, x2: torch.Tensor, time_step: float = 0.5) -> torch.Tensor:
        """Interpolate batch of normalized frames."""
        # Process each batch item
        batch_size, _channels, h, w = x0.shape
        out = torch.empty_like(x0)

        grid_x, grid_y = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
        flow_buf1 = np.empty((h, w, 2), dtype=np.float32)
        flow_buf2 = np.empty((h, w, 2), dtype=np.float32)

        for b in range(batch_size):
            u0 = np.clip(x0[b, 0].cpu().numpy() * 255.0, 0, 255).astype(np.uint8)
            u2 = np.clip(x2[b, 0].cpu().numpy() * 255.0, 0, 255).astype(np.uint8)

            try:
                flow_02 = cv2.calcOpticalFlowFarneback(
                    u0,
                    u2,
                    flow_buf1,
                    pyr_scale=0.5,
                    levels=3,
                    winsize=15,
                    iterations=3,
                    poly_n=5,
                    poly_sigma=1.2,
                    flags=0,
                )
                flow_20 = cv2.calcOpticalFlowFarneback(
                    u2,
                    u0,
                    flow_buf2,
                    pyr_scale=0.5,
                    levels=3,
                    winsize=15,
                    iterations=3,
                    poly_n=5,
                    poly_sigma=1.2,
                    flags=0,
                )

                map_x0 = grid_x + flow_02[..., 0] * time_step
                map_y0 = grid_y + flow_02[..., 1] * time_step
                warp_0 = cv2.remap(
                    x0[b, 0].cpu().numpy(),
                    map_x0,
                    map_y0,
                    interpolation=cv2.INTER_LINEAR,
                    borderMode=cv2.BORDER_REFLECT,
                )

                map_x2 = grid_x + flow_20[..., 0] * (1.0 - time_step)
                map_y2 = grid_y + flow_20[..., 1] * (1.0 - time_step)
                warp_2 = cv2.remap(
                    x2[b, 0].cpu().numpy(),
                    map_x2,
                    map_y2,
                    interpolation=cv2.INTER_LINEAR,
                    borderMode=cv2.BORDER_REFLECT,
                )

                weight_0 = 1.0 - time_step
                weight_2 = time_step
                synth = weight_0 * warp_0 + weight_2 * warp_2
            except Exception as exc:
                log.debug("Flow estimation fallback: %s", exc)
                synth = (1.0 - time_step) * x0[b, 0].cpu().numpy() + time_step * x2[
                    b, 0
                ].cpu().numpy()

            out[b, 0] = torch.from_numpy(np.clip(synth, 0.0, 1.0)).to(x0.device)

        return out


# ---------------------------------------------------------------------------
# High-Level Inference Engine (Handles model loading & lifecycle)
# ---------------------------------------------------------------------------


class AntaraInferencePipeline:
    """Manages model loading, automatic checkpoint discovery, warmup, and inference."""

    def __init__(self, checkpoint_path: str | Path | None = None) -> None:
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.device_name = str(self.device)
        # The version actually served, so responses and /health report it rather than an alias.
        self.model_version: str | None = None
        self.checkpoint_path = self._fetch_registry_checkpoint() or self._resolve_checkpoint_path(
            checkpoint_path
        )
        self.model: nn.Module
        self.backend: str
        self.latency_baseline_ms: float = 0.0

        self._load_model()
        self._warmup()

    def _fetch_registry_checkpoint(self) -> Path | None:
        """Download the aliased registry version's TorchScript checkpoint.

        Opt-in with ANTARA_MODEL_SOURCE=registry. Any failure falls back to local discovery, so
        an unreachable tracking server delays nothing but the model update.
        """
        if os.getenv("ANTARA_MODEL_SOURCE", "local") != "registry":
            return None
        from antara.config import get_settings

        settings = get_settings()
        try:
            import mlflow
            from mlflow import MlflowClient

            mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
            version = MlflowClient().get_model_version_by_alias(
                settings.model_name, settings.model_alias
            )
            dst = settings.outputs_root / "registry" / f"{settings.model_name}-v{version.version}"
            path = Path(
                mlflow.artifacts.download_artifacts(
                    run_id=version.run_id,
                    artifact_path="checkpoint/champion.pt",
                    dst_path=str(dst),
                )
            )
        except Exception as err:
            log.warning("Registry model unavailable (%s); using local checkpoints", err)
            return None
        self.model_version = f"{settings.model_name}:v{version.version}"
        log.info("Serving %s@%s from %s", self.model_version, settings.model_alias, path)
        return path

    def _resolve_checkpoint_path(self, explicit_path: str | Path | None) -> Path | None:
        if explicit_path:
            p = Path(explicit_path)
            if p.is_file():
                return p
        # Check environment and standard locations
        env_path = os.getenv("ANTARA_MODEL_CHECKPOINT")
        if env_path and Path(env_path).is_file():
            return Path(env_path)

        for candidate in (
            Path("checkpoints/champion.pt"),
            Path("checkpoints/model.pt"),
            Path("checkpoints/latest.pt"),
        ):
            if candidate.is_file():
                return candidate
        return None

    def _load_model(self) -> None:
        """Load trained neural checkpoint if available; fall back to baseline seamlessly."""
        if self.checkpoint_path and self.checkpoint_path.is_file():
            try:
                log.info("Loading trained model checkpoint from %s", self.checkpoint_path)
                # Supports TorchScript or standard PyTorch state_dict / model
                loaded = torch.jit.load(str(self.checkpoint_path), map_location=self.device)
                self.model = loaded
                self.model.eval()
                self.backend = f"neural-checkpoint ({self.checkpoint_path.name})"
                return
            except Exception as err:
                log.warning("Could not load checkpoint as TorchScript (%s); trying torch.load", err)
                try:
                    loaded = torch.load(self.checkpoint_path, map_location=self.device)
                    if isinstance(loaded, nn.Module):
                        self.model = loaded.to(self.device)
                        self.model.eval()
                        self.backend = f"neural-checkpoint ({self.checkpoint_path.name})"
                        return
                except Exception as exc:
                    log.error("Failed to load checkpoint %s: %s", self.checkpoint_path, exc)

        # Fallback: Production-grade baseline (zero changes needed downstream)
        log.info("No neural checkpoint found. Initializing MotionFlowInterpolator baseline.")
        self.model = MotionFlowInterpolator().to(self.device)
        self.model.eval()
        self.backend = "motion-flow-baseline"

    def _warmup(self) -> None:
        """Warm up engine and measure baseline CPU/GPU latency on a 256x256 patch."""
        t0 = np.full((256, 256), 285.0, dtype=np.float32)
        t2 = np.full((256, 256), 280.0, dtype=np.float32)
        self.synthesize(t0, t2, time_step=0.5)

        start = time.perf_counter()
        self.synthesize(t0, t2, time_step=0.5)
        self.latency_baseline_ms = round((time.perf_counter() - start) * 1000, 2)
        log.info(
            "Inference pipeline initialized. Backend: %s, Device: %s, Warmup Latency: %.2f ms",
            self.backend,
            self.device,
            self.latency_baseline_ms,
        )

    @torch.inference_mode()
    def synthesize(
        self,
        t0: np.ndarray,
        t2: np.ndarray,
        time_step: float = 0.5,
        target: np.ndarray | None = None,
    ) -> dict[str, Any]:
        """Execute full end-to-end synthesis pipeline.

        1. Clean and validate inputs against physical envelopes.
        2. Preserve NaN off-disk space masks.
        3. Normalize Kelvin to [0, 1] tensor.
        4. Forward through model (neural or baseline).
        5. Denormalize back to Kelvin, clamp, and restore off-disk mask.
        6. Compute validation metrics if ground truth is supplied.
        """
        start = time.perf_counter()

        if t0.shape != t2.shape:
            raise ValueError(f"Shape mismatch: T0 {t0.shape} vs T2 {t2.shape}")

        t0_clean = clean_and_validate_bt(t0)
        t2_clean = clean_and_validate_bt(t2)

        valid_mask = np.isfinite(t0_clean) & np.isfinite(t2_clean)

        mean_val = (
            float(np.nanmean(t0_clean[np.isfinite(t0_clean)]))
            if np.any(np.isfinite(t0_clean))
            else 280.0
        )
        t0_filled = np.where(np.isfinite(t0_clean), t0_clean, mean_val)
        t2_filled = np.where(np.isfinite(t2_clean), t2_clean, mean_val)

        # Normalize to [0, 1]
        span = float(DEFAULT_NORM_MAX_K - DEFAULT_NORM_MIN_K)
        t0_norm = np.clip((t0_filled - DEFAULT_NORM_MIN_K) / span, 0.0, 1.0)
        t2_norm = np.clip((t2_filled - DEFAULT_NORM_MIN_K) / span, 0.0, 1.0)

        # Tensor conversion: (1, 1, H, W)
        x0 = (
            torch.from_numpy(t0_norm).unsqueeze(0).unsqueeze(0).to(self.device, dtype=torch.float32)
        )
        x2 = (
            torch.from_numpy(t2_norm).unsqueeze(0).unsqueeze(0).to(self.device, dtype=torch.float32)
        )

        # Model execution (neural or baseline)
        pred_tensor = self.model(x0, x2, time_step=time_step)
        pred_norm = pred_tensor.squeeze().cpu().numpy()

        # Denormalize to Kelvin and clamp
        pred = pred_norm * span + DEFAULT_NORM_MIN_K
        pred = np.clip(pred, BT_PHYSICAL_MIN_K, BT_PHYSICAL_MAX_K)
        pred[~valid_mask] = np.nan

        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        # Recorded here so every endpoint that runs the model reports it, labelled by the
        # version actually served; a promotion then shows as a new series in Grafana.
        INFERENCE_LATENCY.labels(model_version=self.model_version or self.backend).observe(
            latency_ms / 1000
        )

        finite_vals = pred[np.isfinite(pred)]
        stats = {
            "shape": list(pred.shape),
            "bt_min": round(float(np.min(finite_vals)), 2) if len(finite_vals) else None,
            "bt_max": round(float(np.max(finite_vals)), 2) if len(finite_vals) else None,
            "bt_mean": round(float(np.mean(finite_vals)), 2) if len(finite_vals) else None,
            "bt_std": round(float(np.std(finite_vals)), 2) if len(finite_vals) else None,
            "nan_fraction": round(float(np.isnan(pred).sum() / pred.size), 4),
        }

        metrics = compute_metrics(pred, target) if target is not None else None

        return {
            "synthesized": {
                "shape": list(pred.shape),
                "b64": array_to_b64(pred),
                "stats": stats,
            },
            "metrics": metrics,
            "latency_ms": latency_ms,
            "backend": self.backend,
            "time_step": time_step,
        }


# Global singleton pipeline instance
pipeline = AntaraInferencePipeline()
