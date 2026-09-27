"""Read-side access to the ingested corpus for the serving API.

Indexes are parsed once per (path, mtime); loaded frames sit in a small LRU because a
full-disk `.h5` costs 0.5-2 s to decompress. Everything is keyed off `get_settings().data_root`
at call time, so tests can repoint it.
"""

from __future__ import annotations

import bisect
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from antara.config import get_params, get_settings
from antara.data.eda import Gap, by_window, find_gaps, read_index

FRAME_CACHE_SIZE = 8
# Byte ceiling for the frame LRU. The API shares a small instance with other services, and one
# GOES full disk is ~118 MB as float32, so the default holds about four.
FRAME_CACHE_MAX_BYTES = int(os.getenv("ANTARA_FRAME_CACHE_MB", "512")) * 1_000_000

# The INSAT-3DS calibration LUT maps off-disk space to exactly 180 K rather than a fill value.
INSAT_SPACE_K = 180.0


class UnknownSensorError(KeyError):
    pass


@dataclass(frozen=True)
class Frame:
    t: datetime
    path: Path
    local: bool
    row: dict[str, Any]


@dataclass(frozen=True)
class SensorConfig:
    sensor: str
    cadence_min: float
    tolerance_min: float
    gap_strides_min: tuple[int, ...]

    def triplet_gaps(self) -> list[int]:
        """Gap strides whose midpoint lands on a cadence slot, i.e. that can have a truth frame."""
        out = []
        for g in self.gap_strides_min:
            half = g / 2
            ratio = half / self.cadence_min
            if half > 0 and abs(ratio - round(ratio)) < 1e-9:
                out.append(g)
        return out


def sensors() -> list[str]:
    return list(get_params().get("data", {}).get("sensors", []))


def sensor_config(sensor: str) -> SensorConfig:
    params = get_params()
    data = params.get("data", {})
    if sensor not in data.get("sensors", []):
        raise UnknownSensorError(sensor)
    cadence = float(data.get("cadence_min", {})[sensor])
    tol = float(data.get("cadence_tolerance_min", {}).get(sensor, 1.0))
    strides = tuple(int(g) for g in params.get("triplets", {}).get("gap_strides_min", []))
    return SensorConfig(sensor, cadence, tol, strides)


def frames_dir(sensor: str) -> Path:
    return get_settings().data_root / "frames" / sensor


def index_path(sensor: str) -> Path:
    return frames_dir(sensor) / "index.csv"


# ---------------------------------------------------------------------------
# Index cache
# ---------------------------------------------------------------------------

_index_lock = threading.Lock()
_index_cache: dict[Path, tuple[float, list[dict[str, Any]]]] = {}


def _as_utc(t: datetime) -> datetime:
    return t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)


def load_rows(sensor: str) -> list[dict[str, Any]] | None:
    """Parsed index rows sorted by time, or None when the index is absent."""
    path = index_path(sensor)
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    with _index_lock:
        hit = _index_cache.get(path)
        if hit is not None and hit[0] == mtime:
            return hit[1]
    rows = read_index(path)
    for r in rows:
        r["timestamp"] = _as_utc(r["timestamp"])
    with _index_lock:
        _index_cache[path] = (mtime, rows)
    return rows


def load_frames(sensor: str) -> list[Frame] | None:
    """Index rows as frames with local availability (stat'ed per call, so copies show up)."""
    rows = load_rows(sensor)
    if rows is None:
        return None
    base = frames_dir(sensor)
    out = []
    for r in rows:
        p = base / str(r.get("path") or "")
        out.append(Frame(r["timestamp"], p, bool(r.get("path")) and p.is_file(), r))
    return out


def find_frame(frames: list[Frame], t: datetime, tolerance_min: float) -> Frame | None:
    """Nearest frame to `t` within the tolerance. `frames` must be sorted by time."""
    if not frames:
        return None
    times = [f.t for f in frames]
    i = bisect.bisect_left(times, t)
    best: Frame | None = None
    best_d = timedelta(minutes=tolerance_min)
    for j in (i - 1, i):
        if 0 <= j < len(frames):
            d = abs(frames[j].t - t)
            if d <= best_d:
                best, best_d = frames[j], d
    return best


def parse_time(value: str) -> datetime:
    """ISO-8601 to aware UTC; naive input is taken as UTC. Raises ValueError."""
    return _as_utc(datetime.fromisoformat(value.strip().replace("Z", "+00:00")))


def minutes(x: float) -> float | int:
    """Minute values as JSON ints when whole (30, not 30.0)."""
    return int(x) if float(x).is_integer() else float(x)


def iso(t: datetime) -> str:
    return _as_utc(t).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# Coverage
# ---------------------------------------------------------------------------


def _num(x: Any, nd: int = 4) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return round(v, nd) if np.isfinite(v) else None


def _nanmean(values: list[float]) -> float | None:
    a = np.asarray(values, dtype=np.float64)
    a = a[np.isfinite(a)]
    return float(a.mean()) if a.size else None


def count_triplets(times: list[datetime], gap_min: int, tolerance_min: float) -> int:
    """t0 with t0 + gap/2 and t0 + gap both present, each within the tolerance."""
    tol = timedelta(minutes=tolerance_min)
    half = timedelta(minutes=gap_min / 2)
    full = timedelta(minutes=gap_min)

    def present(t: datetime) -> bool:
        i = bisect.bisect_left(times, t - tol)
        return i < len(times) and times[i] <= t + tol

    return sum(1 for t in times if present(t + half) and present(t + full))


def sensor_coverage(sensor: str, series_points: int = 400) -> dict[str, Any]:
    cfg = sensor_config(sensor)
    frames = load_frames(sensor)
    base: dict[str, Any] = {"sensor": sensor, "cadence_min": minutes(cfg.cadence_min)}
    if frames is None:
        return {**base, "available": False, "reason": f"no index at {index_path(sensor)}"}
    if not frames:
        return {**base, "available": False, "reason": f"index at {index_path(sensor)} is empty"}

    rows = [f.row for f in frames]
    expected = 0
    span_min = 0.0
    gaps: list[Gap] = []
    for group in by_window(rows).values():
        span = (group[-1]["timestamp"] - group[0]["timestamp"]).total_seconds() / 60
        span_min += span
        expected += round(span / cfg.cadence_min) + 1
        gaps += find_gaps(group, cfg.cadence_min, cfg.tolerance_min)
    gaps.sort(key=lambda g: g.after)

    times = [f.t for f in frames]
    n = len(frames)
    idx = np.unique(np.linspace(0, n - 1, min(n, series_points)).round().astype(int))
    return {
        **base,
        "available": True,
        "frames": n,
        "frames_local": sum(f.local for f in frames),
        "first": iso(times[0]),
        "last": iso(times[-1]),
        "span_hours": round(span_min / 60, 2),
        "expected_frames": expected,
        "completeness": round(n / expected, 4) if expected else 0.0,
        "missing_frames": sum(max(g.missing, 0) for g in gaps),
        "gaps": [
            {
                "after": iso(g.after),
                "before": iso(g.before),
                "minutes": round(g.minutes, 2),
                "missing": g.missing,
            }
            for g in gaps
        ],
        "triplets_by_gap": {
            str(g): count_triplets(times, g, cfg.tolerance_min) for g in cfg.triplet_gaps()
        },
        "bt_mean_k": _num(_nanmean([r["bt_mean"] for r in rows]), 2),
        "cloud_fraction_240k": _num(_nanmean([r["cloud_fraction_240k"] for r in rows])),
        "nan_fraction": _num(_nanmean([r["nan_fraction"] for r in rows])),
        "series": [
            {
                "t": iso(times[i]),
                "bt_mean_k": _num(rows[i]["bt_mean"], 2),
                "cloud_fraction_240k": _num(rows[i]["cloud_fraction_240k"]),
            }
            for i in idx
        ],
    }


def local_pairs(frames: list[Frame], cfg: SensorConfig) -> list[dict[str, Any]]:
    """Local (t0, t2) pairs at each triplet gap stride, with truth availability, newest last."""
    local = [f for f in frames if f.local]
    out = []
    for f0 in local:
        for g in cfg.triplet_gaps():
            f2 = find_frame(local, f0.t + timedelta(minutes=g), cfg.tolerance_min)
            if f2 is None or f2 is f0:
                continue
            f1 = find_frame(local, f0.t + timedelta(minutes=g / 2), cfg.tolerance_min)
            out.append(
                {"t0": iso(f0.t), "t2": iso(f2.t), "gap_min": g, "has_truth": f1 is not None}
            )
    return out


# ---------------------------------------------------------------------------
# Pixels
# ---------------------------------------------------------------------------

# Every full-disk decode in the process takes this lock: decoding a GOES frame peaks near 0.7 GB,
# and two at once (a request plus a drift reference) is what exhausts memory.
FRAME_LOAD_LOCK = threading.RLock()
_frame_lock = FRAME_LOAD_LOCK
_frame_cache: OrderedDict[tuple[str, float], np.ndarray] = OrderedDict()


def _read_pixels(sensor: str, path: Path) -> np.ndarray:
    from antara.data.ingest import load_frame

    arr = np.asarray(load_frame(path), dtype=np.float32)
    if not arr.flags.writeable:
        arr = arr.copy()
    arr[~np.isfinite(arr)] = np.nan
    if sensor.startswith("insat"):
        arr[arr <= INSAT_SPACE_K] = np.nan
    return arr


def load_pixels(sensor: str, path: Path) -> np.ndarray:
    """Calibrated BT (float32, NaN off-disk) through the LRU. Treat the result as read-only."""
    key = (str(path), path.stat().st_mtime)
    with _frame_lock:
        arr = _frame_cache.get(key)
        if arr is not None:
            _frame_cache.move_to_end(key)
            return arr
        # Loading under the lock serialises decompression; that is deliberate on a small box,
        # since concurrent full-disk loads would only thrash memory.
        arr = _read_pixels(sensor, path)
        arr.flags.writeable = False
        _frame_cache[key] = arr
        while len(_frame_cache) > FRAME_CACHE_SIZE or (
            len(_frame_cache) > 1
            and sum(a.nbytes for a in _frame_cache.values()) > FRAME_CACHE_MAX_BYTES
        ):
            _frame_cache.popitem(last=False)
        return arr


def clear_caches() -> None:
    with _index_lock:
        _index_cache.clear()
    with _frame_lock:
        _frame_cache.clear()


def crop_window(
    shape: tuple[int, int], size: int, center: tuple[int, int] | None
) -> tuple[int, int, int]:
    """Top-left (row, col) and effective size of a square window clamped inside the frame."""
    h, w = shape
    size = min(size, h, w)
    cr, cc = center if center is not None else (h // 2, w // 2)
    r0 = min(max(int(cr) - size // 2, 0), h - size)
    c0 = min(max(int(cc) - size // 2, 0), w - size)
    return r0, c0, size
