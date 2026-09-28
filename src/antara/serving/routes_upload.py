"""User-supplied frames: inspect one file, or interpolate between two uploaded frames.

Uploads are copied to a temp file under a 64 MB cap, parsed (`antara.serving.uploads`), cropped
straight away and the full frame dropped, so at most one full-disk field is alive per request.
Full-disk decodes share the corpus lock, so an upload never decodes alongside a corpus frame.
"""

from __future__ import annotations

import time
from typing import Annotated, Any

import numpy as np
from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from antara.serving import corpus, uploads
from antara.serving.routes_corpus import (
    DEFAULT_CROP,
    _check_size,
    _config,
    interpolation_payload,
    parse_center,
)
from antara.serving.uploads import ParsedFrame, UploadError, UploadTooLargeError

router = APIRouter(tags=["uploads"])


def _parse_upload(upload: UploadFile, sensor: str | None) -> ParsedFrame:
    name = upload.filename or "upload"
    try:
        # The copy finishes on entering the first context, so the lock covers the parse only.
        with uploads.spooled_to_disk(upload.file, name) as path, corpus.FRAME_LOAD_LOCK:
            return uploads.parse_file(path, name, sensor)
    except UploadTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from None
    except UploadError as exc:
        raise HTTPException(status_code=422, detail=f"{name}: {exc}") from None


@router.post("/v1/frames/inspect")
def inspect_frame(file: Annotated[UploadFile, File()]) -> dict[str, Any]:
    """Shape, variable and BT statistics of an uploaded frame (.nc, .h5, .npz, .npy)."""
    return _parse_upload(file, None).summary()


def _cropped(
    upload: UploadFile,
    sensor: str | None,
    size: int,
    center: tuple[int, int] | None,
    crop: dict[str, Any] | None,
    role: str,
) -> tuple[np.ndarray, dict[str, Any], ParsedFrame, dict[str, Any]]:
    """Parse one upload and cut the shared crop; the first frame fixes the window.

    Returns the crop, the window, the parsed frame (its full field already dropped) and the
    full-frame summary taken before that.
    """
    parsed = _parse_upload(upload, sensor)
    summary = parsed.summary()
    shape = (int(parsed.bt.shape[0]), int(parsed.bt.shape[1]))
    if crop is None:
        r0, c0, s = corpus.crop_window(shape, size, center)
        crop = {"row": r0, "col": c0, "size": s, "frame_shape": list(shape)}
    elif list(shape) != crop["frame_shape"]:
        raise HTTPException(
            status_code=422,
            detail=f"{role} '{parsed.filename}' has shape {list(shape)}, but t0 has "
            f"{crop['frame_shape']}; frames must share a shape",
        )
    r0, c0, s = crop["row"], crop["col"], crop["size"]
    arr = parsed.bt[r0 : r0 + s, c0 : c0 + s].copy()
    parsed.bt = parsed.bt[:0, :0]  # drop the full field before the next upload is read
    if not np.isfinite(arr).any():
        raise HTTPException(
            status_code=422,
            detail=f"{role} '{parsed.filename}' has no valid brightness temperatures in the crop "
            f"(valid range {uploads.BT_PHYSICAL_MIN_K:.0f}-{uploads.BT_PHYSICAL_MAX_K:.0f} K)",
        )
    return arr, crop, parsed, summary


@router.post("/v1/interpolate/upload")
def interpolate_upload(
    t0: Annotated[UploadFile, File()],
    t2: Annotated[UploadFile, File()],
    t1: Annotated[UploadFile | None, File()] = None,
    gap_min: Annotated[int, Form()] = 60,
    sensor: Annotated[str | None, Form()] = None,
    size: Annotated[int, Form()] = DEFAULT_CROP,
    center: Annotated[str | None, Form()] = None,
    include_arrays: Annotated[bool, Form()] = False,
) -> dict[str, Any]:
    """Same response as /v1/interpolate/indexed, from uploaded frames (`source: "upload"`)."""
    start = time.perf_counter()
    sensor = sensor or None
    if sensor is not None:
        _config(sensor)  # 404 for an unknown sensor
    _check_size(size)
    if gap_min <= 0:
        raise HTTPException(status_code=422, detail="'gap_min' must be positive")
    ctr = parse_center(center)

    a0, crop, p0, s0 = _cropped(t0, sensor, size, ctr, None, "t0")
    a2, _, p2, s2 = _cropped(t2, sensor, size, ctr, crop, "t2")
    truth, p1, s1 = None, None, None
    if t1 is not None and (t1.filename or t1.size):
        truth, _, p1, s1 = _cropped(t1, sensor, size, ctr, crop, "t1")

    # Live telemetry is per sensor, so only a known sensor is recorded.
    effective = sensor or (p0.sensor_guess if p0.sensor_guess in corpus.sensors() else None)
    payload = interpolation_payload(effective, a0, a2, truth, include_arrays)
    return {
        "sensor": sensor or p0.sensor_guess,
        "source": "upload",
        "t0": p0.filename,
        "t1": p1.filename if p1 is not None else None,
        "t2": p2.filename,
        "gap_min": gap_min,
        "crop": crop,
        **payload,
        "inputs": {"t0": s0, "t1": s1, "t2": s2},
        "total_ms": round((time.perf_counter() - start) * 1000, 1),
    }
