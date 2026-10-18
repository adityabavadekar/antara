"""Read-side corpus access for the API, keyed off `get_settings().data_root` at call time."""

from __future__ import annotations

import bisect
import contextlib
import hashlib
import logging
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import numpy as np

from antara.config import get_params, get_settings
from antara.data.eda import Gap, by_window, find_gaps, read_index

log = logging.getLogger(__name__)

FRAME_CACHE_SIZE = 8
# Frame LRU byte cap; one GOES full disk is ~118 MB as float32, so the default holds about four.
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


def _is_space_corrected(sensor: str) -> bool:
    from antara.serving import routes_ops

    return routes_ops._is_insat(sensor)


def _scene_stats(sensor: str, rows: list[dict[str, Any]]) -> list[tuple[float, float]]:
    """Per-frame mean BT and cloud fraction; INSAT's 180 K space share is removed, as in drift."""
    from antara.serving import routes_ops

    if not routes_ops._is_insat(sensor):
        return [(r["bt_mean"], r["cloud_fraction_240k"]) for r in rows]
    f0 = routes_ops._offdisk_fraction(sensor, rows)
    out = []
    for r in rows:
        mu, _, cf = routes_ops._space_corrected(r, f0)
        out.append((mu, cf))
    return out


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
    stats = _scene_stats(sensor, rows)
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
        "bt_mean_k": _num(_nanmean([m for m, _ in stats]), 2),
        "cloud_fraction_240k": _num(_nanmean([c for _, c in stats])),
        "space_corrected": stats is not None and _is_space_corrected(sensor),
        "nan_fraction": _num(_nanmean([r["nan_fraction"] for r in rows])),
        "series": [
            {
                "t": iso(times[i]),
                "bt_mean_k": _num(stats[i][0], 2),
                "cloud_fraction_240k": _num(stats[i][1]),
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


# Serialise full-disk decodes: a GOES decode peaks near 0.7 GB and two at once exhaust memory.
FRAME_LOAD_LOCK = threading.RLock()
_frame_lock = FRAME_LOAD_LOCK
_frame_cache: OrderedDict[tuple[str, int, int], np.ndarray] = OrderedDict()

# Decoded frames persist as memory-mapped float16 .npy; its <=0.25 K steps sit under sensor noise.
DISK_CACHE_DTYPE = np.float16
DEFAULT_DISK_CACHE_GB = 4.0


def disk_cache_root() -> Path:
    return get_settings().outputs_root / "frame_cache"


def _disk_cache_limit() -> int:
    """Byte cap from ANTARA_FRAME_DISK_CACHE_GB (read per call); 0 disables the disk cache."""
    try:
        gb = float(os.getenv("ANTARA_FRAME_DISK_CACHE_GB", str(DEFAULT_DISK_CACHE_GB)))
    except ValueError:
        gb = DEFAULT_DISK_CACHE_GB
    return max(0, int(gb * 1e9))


def _disk_path(sensor: str, path: Path, st: os.stat_result) -> Path:
    """Cache file keyed by source path + mtime + size, so a rewritten frame never hits stale."""
    tag = f"{path.resolve()}|{st.st_mtime_ns}|{st.st_size}"
    digest = hashlib.sha256(tag.encode()).hexdigest()[:16]
    return disk_cache_root() / sensor / f"{path.stem}.{digest}.npy"


# No memmap on Windows (dev/CI only): an open map locks the file, so eviction could not delete it.
_MMAP_MODE: Literal["r"] | None = None if os.name == "nt" else "r"
USES_MMAP = _MMAP_MODE is not None


def _try_unlink(path: Path) -> None:
    """Best-effort delete; Windows refuses while another request has the file memory-mapped."""
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        log.debug("frame cache %s not removed yet: %s", path, exc)


def _open_disk(target: Path) -> np.ndarray | None:
    try:
        arr = np.load(target, mmap_mode=_MMAP_MODE, allow_pickle=False)
    except FileNotFoundError:
        return None
    except Exception as exc:  # truncated or corrupt: drop it and decode again
        log.warning("frame cache %s unreadable (%s); re-decoding", target, exc)
        _try_unlink(target)
        return None
    if not USES_MMAP:
        arr.setflags(write=False)  # a shared cached frame, as immutable as the memory map
    with contextlib.suppress(OSError):
        os.utime(target)  # recency for the oldest-first eviction
    return arr


def _write_disk(target: Path, arr: np.ndarray) -> np.ndarray | None:
    """Write atomically (temp + rename), evict over the cap, and reopen memory-mapped."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.{os.getpid()}.part")
    try:
        with tmp.open("wb") as fh:
            np.save(fh, arr.astype(DISK_CACHE_DTYPE), allow_pickle=False)
        os.replace(tmp, target)
    except OSError as exc:
        _try_unlink(tmp)
        log.warning("frame cache write %s failed: %s", target, exc)
        return None
    stem = target.name.split(".", 1)[0]
    for old in target.parent.glob(f"{stem}.*.npy"):
        if old != target:
            _try_unlink(old)
    _evict_disk(keep=target)
    return _open_disk(target)


def _evict_disk(keep: Path) -> None:
    limit = _disk_cache_limit()
    entries = []
    for p in disk_cache_root().glob("*/*.npy"):
        try:
            st = p.stat()
        except OSError:
            continue
        entries.append((st.st_mtime, st.st_size, p))
    total = sum(size for _, size, _ in entries)
    for _, size, p in sorted(entries):
        if total <= limit:
            break
        if p == keep:
            continue
        _try_unlink(p)
        total -= size


def _read_pixels(sensor: str, path: Path) -> np.ndarray:
    from antara.data.ingest import load_frame

    arr = np.asarray(load_frame(path), dtype=np.float32)
    if not arr.flags.writeable:
        arr = arr.copy()
    arr[~np.isfinite(arr)] = np.nan
    if sensor.startswith("insat"):
        arr[arr <= INSAT_SPACE_K] = np.nan
    return arr


def _in_memory_bytes(arrays: Any) -> int:
    """Resident size of the LRU: memory-mapped frames live in the page cache, not here."""
    return sum(a.nbytes for a in arrays if not isinstance(a, np.memmap))


def load_pixels(sensor: str, path: Path) -> np.ndarray:
    """Calibrated BT (NaN off-disk), read-only; crop it with `crop_kelvin` before using it."""
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    with _frame_lock:
        arr = _frame_cache.get(key)
        if arr is not None:
            _frame_cache.move_to_end(key)
            return arr
        # Serialising decompression is deliberate: concurrent full-disk loads only thrash memory.
        use_disk = _disk_cache_limit() > 0
        target = _disk_path(sensor, path, st) if use_disk else None
        cached = _open_disk(target) if target is not None else None
        if cached is None:
            full = _read_pixels(sensor, path)
            cached = _write_disk(target, full) if target is not None else None
            if cached is None:
                full.flags.writeable = False
                cached = full
            del full
        arr = cached
        _frame_cache[key] = arr
        while len(_frame_cache) > FRAME_CACHE_SIZE or (
            len(_frame_cache) > 1
            and _in_memory_bytes(_frame_cache.values()) > FRAME_CACHE_MAX_BYTES
        ):
            _frame_cache.popitem(last=False)
        return arr


def crop_kelvin(arr: np.ndarray, r0: int, c0: int, size: int) -> np.ndarray:
    """A writable float32 copy of one window; only the window is read from a memmap."""
    return np.array(arr[r0 : r0 + size, c0 : c0 + size], dtype=np.float32, copy=True)


def index_mtime(sensor: str) -> int | None:
    """index.csv mtime (ns) for cache keys; None when there is no index."""
    try:
        return index_path(sensor).stat().st_mtime_ns
    except OSError:
        return None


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
