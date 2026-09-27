"""Day-long densification: every consecutive frame pair gets its synthesized middle frame.

Memory: at most two full-disk frames are held (the pair), plus one synthesized frame. The model
runs on overlapping tiles rather than the whole disk, because a width-32 GapUNet on a 2816x2805
INSAT disk needs several GB of activations; on 512 px tiles it stays in the low hundreds of MB,
and the output keeps the native grid (no downsampling or cropping). Each tile carries a margin
that is discarded, so tile seams do not show.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import torch

from antara.training.config import NORM_MAX_K, NORM_MIN_K

log = logging.getLogger(__name__)

TILE = 512
MARGIN = 32
# INSAT's LUT maps off-disk space to exactly its 180 K floor instead of NaN.
INSAT_SPACE_K = 180.0


@dataclass(frozen=True)
class DayFrames:
    frames: list[tuple[datetime, Path]]
    pairs: list[tuple[int, int]]
    skipped: list[tuple[datetime, datetime]]


def day_frames(index_path: Path, day: date, cadence_min: float, tolerance_min: float) -> DayFrames:
    """Local frames from `day` 00:00 to the next 00:00 inclusive, and the pairs to densify.

    A pair whose spacing is not one cadence step spans a missing granule, and is skipped.
    """
    from antara.data.eda import read_index

    start = datetime.combine(day, time(), tzinfo=UTC)
    end = start + timedelta(days=1)
    frames = []
    for r in read_index(index_path):
        ts = r["timestamp"] if r["timestamp"].tzinfo else r["timestamp"].replace(tzinfo=UTC)
        path = index_path.parent / str(r.get("path", ""))
        if start <= ts <= end and r.get("path") and path.is_file():
            frames.append((ts, path))
    frames.sort()
    pairs, skipped = [], []
    for i in range(len(frames) - 1):
        gap = (frames[i + 1][0] - frames[i][0]).total_seconds() / 60.0
        if abs(gap - cadence_min) <= tolerance_min:
            pairs.append((i, i + 1))
        else:
            skipped.append((frames[i][0], frames[i + 1][0]))
    return DayFrames(frames, pairs, skipped)


def _tiles(h: int, w: int, tile: int, margin: int) -> Iterator[tuple[slice, slice, slice, slice]]:
    """(input rows, input cols, output rows within input, output cols within input)."""
    for y in range(0, h, tile):
        for x in range(0, w, tile):
            y0, x0 = max(y - margin, 0), max(x - margin, 0)
            y1, x1 = min(y + tile + margin, h), min(x + tile + margin, w)
            yield (
                slice(y0, y1),
                slice(x0, x1),
                slice(y - y0, y - y0 + min(tile, h - y)),
                slice(x - x0, x - x0 + min(tile, w - x)),
            )


@torch.inference_mode()
def synthesize(
    model: Any,
    t0: np.ndarray,
    t2: np.ndarray,
    gap_min: float,
    sensor: str,
    device: torch.device,
    tile: int = TILE,
    margin: int = MARGIN,
) -> np.ndarray:
    """The middle frame in Kelvin; NaN wherever either input is off-disk or invalid."""
    valid = np.isfinite(t0) & np.isfinite(t2)
    if sensor.startswith("insat"):
        valid &= (t0 > INSAT_SPACE_K) & (t2 > INSAT_SPACE_K)
    fill = float(np.nanmean(np.where(valid, t0, np.nan))) if valid.any() else 280.0
    span = NORM_MAX_K - NORM_MIN_K

    def norm(a: np.ndarray) -> np.ndarray:
        return np.clip((np.where(valid, a, fill) - NORM_MIN_K) / span, 0.0, 1.0).astype(np.float32)

    a, b = norm(t0), norm(t2)
    out = np.full(t0.shape, np.nan, dtype=np.float32)
    h, w = t0.shape
    for ys, xs, oy, ox in _tiles(h, w, tile, margin):
        x0 = torch.from_numpy(np.ascontiguousarray(a[ys, xs]))[None, None].to(device)
        x2 = torch.from_numpy(np.ascontiguousarray(b[ys, xs]))[None, None].to(device)
        pred = model(x0, x2, 0.5, float(gap_min))[0, 0].float().cpu().numpy()
        out[ys, xs][oy, ox] = pred[oy, ox] * span + NORM_MIN_K
    out[~valid] = np.nan
    return out


def observed(frame: np.ndarray, sensor: str) -> np.ndarray:
    """An input frame as written: INSAT space pixels as NaN, like the synthesized frames."""
    if sensor.startswith("insat"):
        frame = np.where(frame > INSAT_SPACE_K, frame, np.nan).astype(np.float32)
    return frame


def densify_day(
    model: Any,
    frames: DayFrames,
    out_path: Path,
    sensor: str,
    device: torch.device,
    attrs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Write observed and synthesized frames in time order, streaming one pair at a time."""
    from antara.data.ingest import load_frame
    from antara.data.netcdf import DensifiedNetCDF

    first = load_frame(frames.frames[0][1])
    shape = (int(first.shape[0]), int(first.shape[1]))
    pair_starts = dict(frames.pairs)
    synthesized = 0
    with DensifiedNetCDF(
        out_path,
        shape,
        sensor,
        title=f"Antara {sensor} brightness-temperature temporal densification",
        attrs=attrs,
    ) as writer:
        current = first
        for i, (ts, _path) in enumerate(frames.frames):
            if current.shape != shape:
                raise ValueError(f"{frames.frames[i][1].name}: grid {current.shape} != {shape}")
            writer.append(ts, observed(current, sensor), synthesized=False)
            if i + 1 == len(frames.frames):
                break
            nxt = load_frame(frames.frames[i + 1][1])
            if i in pair_starts and nxt.shape == shape:
                t_next = frames.frames[i + 1][0]
                gap = (t_next - ts).total_seconds() / 60.0
                mid = synthesize(model, current, nxt, gap, sensor, device)
                writer.append(ts + (t_next - ts) / 2, mid, synthesized=True)
                synthesized += 1
                del mid
            current = nxt
    return {
        "path": str(out_path),
        "observed": len(frames.frames),
        "synthesized": synthesized,
        "skipped_pairs": len(frames.skipped),
        "shape": list(shape),
    }
