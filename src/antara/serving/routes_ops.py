"""Router B: drift, monitoring status, model registry and evaluation runs.

Every endpoint answers 200 with `available: false` and a reason when a source (index, local
frames, MLflow) is missing, never fake numbers. Handlers are sync, so FastAPI runs them in its
threadpool and a slow MLflow or a first reference build never blocks the event loop.
"""

from __future__ import annotations

import base64
import binascii
import logging
import math
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from antara import monitoring
from antara.config import get_params, get_settings
from antara.data.eda import read_index
from antara.serving import cache, registry, telemetry

log = logging.getLogger(__name__)

router = APIRouter(tags=["ops"])

VMIN_K, VMAX_K = 180.0, 330.0
CLOUD_THRESHOLD_K = 240.0
# INSAT's LUT maps off-disk space to exactly 180 K; those pixels are not scene.
INSAT_SPACE_K = 180.0
# Off-disk share of an INSAT-3DS full disk (fixed by the scan geometry, measured on local
# frames); used to correct index statistics only when no local frame is available to measure it.
INSAT_OFFDISK_FRACTION_DEFAULT = 0.2716
PSI_MAX_FRAMES = 8
PSI_PIXEL_STRIDE = 4
MAX_FRAME_PIXELS = 6000 * 6000


# --------------------------------------------------------------------------- config


def _params() -> dict[str, Any]:
    try:
        return get_params()
    except Exception as exc:
        log.warning("params.yaml unreadable: %s", exc)
        return {}


def _sensors() -> list[str]:
    return list(_params().get("data", {}).get("sensors", []))


def _monitor_params() -> dict[str, Any]:
    return _params().get("monitor", {}) or {}


def _index_path(sensor: str) -> Path:
    return get_settings().data_root / "frames" / sensor / "index.csv"


def _is_insat(sensor: str) -> bool:
    return sensor.startswith("insat")


def _mask_space(sensor: str, bt: np.ndarray) -> np.ndarray:
    out = np.array(bt, dtype=np.float32, copy=True)
    if _is_insat(sensor):
        out[out <= INSAT_SPACE_K] = np.nan
    return out


def _finite_or_none(x: float) -> float | None:
    return float(x) if x is not None and math.isfinite(x) else None


# --------------------------------------------------------------------------- references

_ref_lock = threading.Lock()
_index_refs: dict[str, tuple[tuple, dict[str, Any] | None]] = {}
_hist_refs: dict[str, tuple[tuple, dict[str, Any] | None]] = {}
_offdisk: dict[str, float] = {}


def clear_caches() -> None:
    """For tests."""
    with _ref_lock:
        _index_refs.clear()
        _hist_refs.clear()
        _offdisk.clear()


def _mtime_key(path: Path) -> tuple:
    try:
        st = path.stat()
        return (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        return (str(path), None, None)


def _local_rows(sensor: str, rows: list[dict]) -> list[Path]:
    folder = _index_path(sensor).parent
    out = []
    for r in rows:
        p = folder / str(r.get("path", ""))
        if r.get("path") and p.is_file():
            out.append(p)
    return out


def _offdisk_fraction(sensor: str, rows: list[dict]) -> float:
    """Share of an INSAT full disk that is space, measured once on a local frame."""
    if sensor in _offdisk:
        return _offdisk[sensor]
    frac = INSAT_OFFDISK_FRACTION_DEFAULT
    for path in _local_rows(sensor, rows)[:1]:
        try:
            from antara.data.ingest import load_frame
            from antara.serving.corpus import FRAME_LOAD_LOCK

            with FRAME_LOAD_LOCK:
                bt = load_frame(path)
            finite = bt[np.isfinite(bt)]
            if finite.size:
                frac = float((finite <= INSAT_SPACE_K).mean())
        except Exception as exc:
            log.warning("off-disk fraction from %s failed: %s", path, exc)
    _offdisk[sensor] = frac
    return frac


def _space_corrected(row: dict, f0: float) -> tuple[float, float, float]:
    """Index stats of an INSAT frame with the 180 K space pixels removed, from the stats alone.

    The index was computed over the whole disk, space included; the live frame is compared with
    space masked, so the reference has to be too. With a share f0 at exactly 180 K:
    on-disk mean m = (mu - f0*180) / (1 - f0), cloud fraction (cf - f0) / (1 - f0), and variance
    from the pooled-variance identity.
    """
    mu, sd, cf = row["bt_mean"], row["bt_std"], row["cloud_fraction_240k"]
    if not (0.0 < f0 < 1.0) or not row.get("bt_min", math.nan) <= INSAT_SPACE_K:
        return mu, sd, cf
    m = (mu - f0 * INSAT_SPACE_K) / (1.0 - f0)
    var = (sd**2 - f0 * (INSAT_SPACE_K - mu) ** 2) / (1.0 - f0) - (m - mu) ** 2
    cf_on = (cf - f0) / (1.0 - f0)
    return m, math.sqrt(max(var, 0.0)), min(max(cf_on, 0.0), 1.0)


def index_reference(sensor: str) -> dict[str, Any] | None:
    """Per-frame index statistics for the z-tests, cached until index.csv changes."""
    path = _index_path(sensor)
    key = _mtime_key(path)
    with _ref_lock:
        hit = _index_refs.get(sensor)
        if hit is not None and hit[0] == key:
            return hit[1]
        ref = _build_index_reference(sensor, path)
        _index_refs[sensor] = (key, ref)
        return ref


def _build_index_reference(sensor: str, path: Path) -> dict[str, Any] | None:
    try:
        rows = read_index(path)
    except Exception as exc:
        log.warning("index %s unreadable: %s", path, exc)
        return None
    if not rows:
        return None
    f0 = _offdisk_fraction(sensor, rows) if _is_insat(sensor) else 0.0
    stats = np.array(
        [
            _space_corrected(r, f0)
            if _is_insat(sensor)
            else (r["bt_mean"], r["bt_std"], r["cloud_fraction_240k"])
            for r in rows
        ],
        dtype=np.float64,
    )
    means, stds, clouds = stats[:, 0], stats[:, 1], stats[:, 2]
    ref = {
        "frames": len(rows),
        "bt_mean_k": _finite_or_none(np.nanmean(means)),
        "bt_std_k": _finite_or_none(np.nanmean(stds)),
        "cloud_fraction_240k": _finite_or_none(np.nanmean(clouds)),
        "bt_mean_spread_k": _finite_or_none(np.nanstd(means)),
        "cloud_fraction_spread": _finite_or_none(np.nanstd(clouds)),
        "space_masked": _is_insat(sensor),
    }
    if _is_insat(sensor):
        ref["offdisk_fraction"] = round(f0, 4)
    return ref


def _z_reference(ref: dict[str, Any]) -> dict[str, tuple[float, float]]:
    def pair(mean_key: str, spread_key: str) -> tuple[float, float]:
        mean, spread = ref.get(mean_key), ref.get(spread_key)
        return (
            math.nan if mean is None else mean,
            math.nan if spread is None else spread,
        )

    return {
        "bt_mean": pair("bt_mean_k", "bt_mean_spread_k"),
        "cloud_fraction": pair("cloud_fraction_240k", "cloud_fraction_spread"),
    }


def histogram_reference(sensor: str, bins: int) -> tuple[dict[str, Any] | None, str | None]:
    """Reference BT histogram over (a sample of) the local frames; (None, reason) when none."""
    path = _index_path(sensor)
    try:
        rows = read_index(path)
    except Exception as exc:
        return None, f"index unreadable: {exc}"
    local = _local_rows(sensor, rows)
    if not local:
        return None, f"no local frames for {sensor}; PSI needs pixels, z-tests use the index"
    pick = [local[int(i)] for i in np.linspace(0, len(local) - 1, min(PSI_MAX_FRAMES, len(local)))]
    pick = list(dict.fromkeys(pick))
    key = (bins, tuple(str(p) for p in pick))
    with _ref_lock:
        hit = _hist_refs.get(sensor)
        if hit is not None and hit[0] == key:
            ref = hit[1]
            return ref, None if ref else "no usable pixels in local frames"
        ref = _build_hist_reference(sensor, pick, bins)
        _hist_refs[sensor] = (key, ref)
    return ref, None if ref else "no usable pixels in local frames"


def _build_hist_reference(sensor: str, paths: list[Path], bins: int) -> dict[str, Any] | None:
    from antara.data.ingest import load_frame
    from antara.serving.corpus import FRAME_LOAD_LOCK

    counts = np.zeros(bins, dtype=np.float64)
    used = 0
    for p in paths:
        try:
            with FRAME_LOAD_LOCK:
                bt = _mask_space(sensor, load_frame(p)[::PSI_PIXEL_STRIDE, ::PSI_PIXEL_STRIDE])
        except Exception as exc:
            log.warning("reference frame %s unreadable: %s", p, exc)
            continue
        n = int(np.isfinite(bt).sum())
        if n == 0:
            continue
        counts += monitoring.bt_histogram(bt, bins, VMIN_K, VMAX_K) * n
        used += 1
    total = counts.sum()
    if total == 0:
        return None
    return {"hist": counts / total, "pixels": int(total), "frames": used}


# --------------------------------------------------------------------------- serialisation


def _test_json(d: monitoring.DriftResult) -> dict[str, Any]:
    out: dict[str, Any] = {
        "name": d.name,
        "statistic": _finite_or_none(d.statistic),
        "threshold": d.threshold,
        "drifted": bool(d.drifted),
    }
    if d.p_value is not None:
        out["p_value"] = _finite_or_none(d.p_value)
    return out


def _now() -> datetime:
    return datetime.now(UTC)


# --------------------------------------------------------------------------- drift/check


class DriftCheckRequest(BaseModel):
    sensor: str
    frame_b64: str | None = Field(default=None, description="float32 little-endian bytes, base64")
    shape: list[int] | None = Field(default=None, description="[h, w], required with frame_b64")
    frame: list[list[float | None]] | None = Field(default=None, description="2D array in Kelvin")


def _decode_frame(req: DriftCheckRequest) -> np.ndarray:
    if req.frame_b64 is not None:
        if not req.shape or len(req.shape) != 2 or min(req.shape) <= 0:
            raise HTTPException(422, "shape [h, w] with positive sizes is required with frame_b64")
        h, w = req.shape
        if h * w > MAX_FRAME_PIXELS:
            raise HTTPException(422, f"frame too large: {h}x{w}")
        try:
            raw = base64.b64decode(req.frame_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(422, f"frame_b64 is not valid base64: {exc}") from exc
        if len(raw) != h * w * 4:
            raise HTTPException(
                422, f"frame_b64 holds {len(raw)} bytes; shape {h}x{w} float32 needs {h * w * 4}"
            )
        return np.frombuffer(raw, dtype="<f4").reshape(h, w).astype(np.float32)
    if req.frame is not None:
        try:
            arr = np.array(
                [[np.nan if v is None else v for v in row] for row in req.frame], dtype=np.float32
            )
        except ValueError as exc:
            raise HTTPException(422, f"frame must be a rectangular 2D array: {exc}") from exc
        if arr.ndim != 2 or arr.size == 0:
            raise HTTPException(422, "frame must be a non-empty 2D array")
        return arr
    raise HTTPException(422, "provide frame_b64 with shape, or frame")


def _check_sensor(sensor: str) -> None:
    sensors = _sensors()
    if sensors and sensor not in sensors:
        raise HTTPException(404, f"unknown sensor '{sensor}'; known: {', '.join(sensors)}")


@router.post("/v1/drift/check")
def drift_check(req: DriftCheckRequest) -> dict[str, Any]:
    _check_sensor(req.sensor)
    bt = _mask_space(req.sensor, _decode_frame(req))
    finite = bt[np.isfinite(bt)]
    current = {
        "bt_mean_k": _finite_or_none(finite.mean()) if finite.size else None,
        "bt_std_k": _finite_or_none(finite.std()) if finite.size else None,
        "cloud_fraction_240k": _finite_or_none((finite < CLOUD_THRESHOLD_K).mean())
        if finite.size
        else None,
        "nan_fraction": float(1.0 - finite.size / bt.size),
    }
    ref = index_reference(req.sensor)
    if ref is None:
        return {
            "sensor": req.sensor,
            "available": False,
            "reason": f"no index for {req.sensor} at {_index_path(req.sensor)}",
            "reference": None,
            "current": current,
            "tests": [],
            "drifted": False,
        }
    if finite.size == 0:
        return {
            "sensor": req.sensor,
            "available": False,
            "reason": "frame has no finite on-disk pixels",
            "reference": ref,
            "current": current,
            "tests": [],
            "drifted": False,
        }

    tests = monitoring.prediction_drift(
        {
            "bt_mean": float(finite.mean()),
            "cloud_fraction": float((finite < CLOUD_THRESHOLD_K).mean()),
        },
        _z_reference(ref),
    )
    mon = _monitor_params()
    bins = int(mon.get("histogram_bins", 64))
    psi_threshold = float(mon.get("psi_threshold", 0.2))
    hist_ref, psi_reason = histogram_reference(req.sensor, bins)
    out_ref = dict(ref)
    if hist_ref is not None:
        cur_hist = monitoring.bt_histogram(finite, bins, VMIN_K, VMAX_K)
        tests.append(
            monitoring.psi_from_histograms(
                hist_ref["hist"], cur_hist, psi_threshold, hist_ref["pixels"], int(finite.size)
            )
        )
        out_ref["psi_reference_frames"] = hist_ref["frames"]
    else:
        out_ref["psi_reason"] = psi_reason

    result: dict[str, Any] = {
        "sensor": req.sensor,
        "available": True,
        "reference": out_ref,
        "current": current,
        "tests": [_test_json(t) for t in tests],
        "drifted": any(t.drifted for t in tests),
    }
    if psi_reason:
        result["psi_reason"] = psi_reason
    return result


# --------------------------------------------------------------------------- monitoring


def _sensor_status(sensor: str) -> tuple[dict[str, Any], list[monitoring.DriftResult]]:
    records = telemetry.recent(sensor)
    ref = index_reference(sensor)
    live = None
    if records:
        live = {
            "bt_mean_k": float(np.mean([r.bt_mean_k for r in records])),
            "cloud_fraction_240k": float(np.mean([r.cloud_fraction_240k for r in records])),
        }
    tests: list[monitoring.DriftResult] = []
    if live is not None and ref is not None:
        tests = monitoring.prediction_drift(
            {"bt_mean": live["bt_mean_k"], "cloud_fraction": live["cloud_fraction_240k"]},
            _z_reference(ref),
        )
    out: dict[str, Any] = {
        "sensor": sensor,
        "requests": len(records),
        "last_request": records[-1].t.isoformat() if records else None,
        "live": live,
        "reference": ref,
        "drifted": any(t.drifted for t in tests),
        "tests": [_test_json(t) for t in tests],
    }
    if ref is None:
        out["reason"] = f"no index for {sensor}"
    elif live is None:
        out["reason"] = "no served predictions yet"
    return out, tests


def _count_new_frames(sensors: list[str], since: datetime | None) -> int:
    n = 0
    for sensor in sensors:
        try:
            rows = read_index(_index_path(sensor))
        except Exception:
            continue
        n += sum(1 for r in rows if since is None or _aware(r["timestamp"]) > since)
    return n


def _aware(t: datetime) -> datetime:
    return t if t.tzinfo is not None else t.replace(tzinfo=UTC)


def _retrain_block(drift: list[monitoring.DriftResult], sensors: list[str]) -> dict[str, Any]:
    retrain = _params().get("retrain", {}) or {}
    min_new = int(retrain.get("min_new_frames", 2000))
    ssim_floor = float(retrain.get("ssim_floor", 0.0))
    note = None
    try:
        last = registry.last_training_run()
        if last is None:
            note = "no finished training run in MLflow; counting every indexed frame"
    except registry.RegistryUnavailableError as exc:
        last = None
        note = f"{exc}; counting every indexed frame"
    since = datetime.fromisoformat(last["end_time"]) if last and last.get("end_time") else None
    new_frames = _count_new_frames(sensors, since)
    # Shadow SSIM on the high-cadence sensors is not measured yet (monitoring.shadow_ssim).
    trigger, reason = monitoring.retrain_decision(drift, None, ssim_floor, min_new, new_frames)
    if note:
        reason = f"{reason} ({note})"
    return {
        "trigger": trigger,
        "reason": reason,
        "new_frames": new_frames,
        "min_new_frames": min_new,
        "last_training_run": last,
        "days_since_last_run": round((_now() - since).total_seconds() / 86400.0, 2)
        if since
        else None,
    }


@router.get("/v1/monitoring/status")
def monitoring_status() -> dict[str, Any]:
    sensors = _sensors()
    statuses = []
    drift: list[monitoring.DriftResult] = []
    for sensor in sensors:
        status, tests = _sensor_status(sensor)
        statuses.append(status)
        drift += [
            monitoring.DriftResult(f"{sensor}/{t.name}", t.statistic, t.threshold, t.drifted)
            for t in tests
        ]
    available = any(s["reference"] is not None for s in statuses)
    out: dict[str, Any] = {
        "available": available,
        "sensors": statuses,
        "retrain": _retrain_block(drift, sensors),
    }
    if not available:
        out["reason"] = f"no frame index under {get_settings().data_root / 'frames'}"
    return out


# --------------------------------------------------------------------------- registry


def _serving() -> dict[str, Any] | None:
    try:
        from antara.serving.inference import pipeline
    except Exception as exc:
        log.warning("inference pipeline unavailable: %s", exc)
        return None
    ckpt = pipeline.checkpoint_path
    return {
        "backend": pipeline.backend,
        "device": pipeline.device_name,
        "latency_baseline_ms": round(float(pipeline.latency_baseline_ms), 2),
        "checkpoint": str(ckpt) if ckpt else None,
    }


@router.get("/v1/model/info", response_model=None)
def model_info(request: Request) -> Response:
    # The MLflow part is cached (L1 + Redis) inside `registry`; here only validators are added,
    # so an MLflow outage is never pinned for longer than the registry's failure TTL.
    return cache.json_response(
        request, "model_info", _settings_key(), 0, _model_info, cache.PUBLIC_SHORT
    )


def _settings_key() -> dict[str, Any]:
    s = get_settings()
    return {
        "uri": s.mlflow_tracking_uri,
        "experiment": s.mlflow_experiment,
        "model": s.model_name,
        "alias": s.model_alias,
        "public": s.mlflow_public_url,
    }


def _model_info() -> dict[str, Any]:
    from antara.serving.model_card import build_card

    settings = get_settings()
    reg = registry.model_registry()
    rec = reg.get("registry") or {}
    return {
        "available": True,
        "name": settings.model_name,
        "alias": settings.model_alias,
        "serving": _serving(),
        **reg,
        "card": build_card(reg),
        "mlflow_run_url": registry.run_url(rec.get("experiment_id"), rec.get("run_id")),
        "mlflow_model_url": registry.model_version_url(settings.model_name, rec.get("version")),
    }


@router.get("/v1/evaluation/runs", response_model=None)
def evaluation_runs(request: Request) -> Response:
    return cache.json_response(
        request, "evaluation_runs", _settings_key(), 0, registry.evaluation_runs, cache.PUBLIC_SHORT
    )
