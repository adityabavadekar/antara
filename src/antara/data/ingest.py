"""The ingest loop: fetch, extract, index, prune, one granule at a time.

Sensor differences live in `goes`, `himawari` and `insat`. This module owns what is common:
the disk budget, the resumable index, and pruning the granule in a `finally` so a failed
conversion cannot leak disk.
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import shutil
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from types import ModuleType

import numpy as np

from antara.data import goes, himawari, insat
from antara.data.types import (
    MIN_FREE_BYTES,
    STORE_DTYPE,
    STORE_SUFFIX,
    FrameMeta,
    GranuleRef,
    Progress,
)

log = logging.getLogger(__name__)

SENSORS: dict[str, ModuleType] = {
    "goes19": goes,
    "himawari9": himawari,
    "insat3ds": insat,
    "insat3dr": insat,
}

INDEX_FIELDS = [
    "sensor",
    "timestamp",
    "path",
    "shape",
    "bt_min",
    "bt_max",
    "bt_mean",
    "bt_std",
    "nan_fraction",
    "cloud_fraction_240k",
    "cloud_fraction_260k",
    "source_bytes",
    "stored_bytes",
    "stored_dtype",
    "window",
    "geo_bounds",
    "attrs",
]


def describe(bt: np.ndarray, dice_thresholds_k: tuple[float, float] = (240.0, 260.0)) -> dict:
    """Scene statistics. NaN-aware: off-disk is ~22% of a GOES full disk."""
    finite = np.isfinite(bt)
    n = int(finite.sum())
    cold, mid = dice_thresholds_k
    return {
        "shape": (int(bt.shape[0]), int(bt.shape[1])),
        "bt_min": float(np.nanmin(bt)) if n else float("nan"),
        "bt_max": float(np.nanmax(bt)) if n else float("nan"),
        "bt_mean": float(np.nanmean(bt)) if n else float("nan"),
        "bt_std": float(np.nanstd(bt)) if n else float("nan"),
        "nan_fraction": float(1.0 - n / bt.size),
        "cloud_fraction_240k": float((bt[finite] < cold).mean()) if n else 0.0,
        "cloud_fraction_260k": float((bt[finite] < mid).mean()) if n else 0.0,
    }


def store(
    bt: np.ndarray,
    dst: Path,
    raw: dict[str, object] | None = None,
    calibration: dict[str, object] | None = None,
    source: dict[str, object] | None = None,
) -> int:
    """Write the frame plus what is needed to re-derive it. Returns the byte count.

    HDF5 with shuffle+gzip rather than `savez_compressed`: the byte transpose exploits the
    low entropy of the high byte in 12-bit sensor counts, which zlib alone cannot, and lands
    under the size of the source granule instead of over it.

    Raw arrays and the calibration table travel with the frame, so a wrong conversion can be
    undone without re-downloading. `matrix` is written only when the raw arrays cannot
    reproduce it, since keeping both doubles the frame for no information.
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    import h5py

    arrays: dict[str, np.ndarray] = {}
    for key, value in (raw or {}).items():
        if isinstance(value, np.ndarray):
            arrays[f"raw_{key}"] = value
    derivable = bool(calibration and calibration.get("reversible")) and (
        "raw_packed" in arrays or {"raw_counts", "raw_lut"} <= set(arrays)
    )
    if not derivable:
        arrays["matrix"] = bt.astype(STORE_DTYPE)

    tmp = dst.with_suffix(dst.suffix + ".part")
    with h5py.File(tmp, "w") as f:
        for name, arr in arrays.items():
            small = arr.size < 4096
            f.create_dataset(
                name,
                data=arr,
                compression="gzip",
                compression_opts=9,
                shuffle=not small,
                chunks=None if small else True,
            )
        if calibration:
            f.attrs["calibration_json"] = json.dumps(calibration, default=str)
        if source:
            f.attrs["source_json"] = json.dumps(source, default=str)
        f.attrs["stored_dtype"] = np.dtype(STORE_DTYPE).name
    tmp.rename(dst)
    return dst.stat().st_size


def read_attrs(path: Path) -> dict[str, object]:
    """Calibration and source provenance recorded with a stored frame."""
    import h5py

    with h5py.File(path, "r") as f:
        out: dict[str, object] = {}
        for key in ("calibration_json", "source_json"):
            if key in f.attrs:
                out[key.removesuffix("_json")] = json.loads(str(f.attrs[key]))
        return out


def load_frame(path: Path) -> np.ndarray:
    """Calibrated BT for a stored frame, from `matrix` or re-derived from the raw arrays."""
    import h5py

    with h5py.File(path, "r") as f:
        if "matrix" in f:
            return f["matrix"][:].astype("f4")
    bt = recalibrate(path)
    if bt is None:
        raise ValueError(f"{path}: neither matrix nor reversible raw arrays")
    return bt


def stored_arrays(path: Path) -> list[str]:
    """Array names in a stored frame, for verifying reversibility without loading it."""
    import h5py

    with h5py.File(path, "r") as f:
        return sorted(f.keys())


def recalibrate(path: Path) -> np.ndarray | None:
    """Re-derive BT from the stored raw arrays, ignoring `matrix`.

    Returns None when the frame holds no reversible raw data.
    """
    import h5py

    with h5py.File(path, "r") as f:
        if "calibration_json" not in f.attrs:
            return None
        cal = json.loads(str(f.attrs["calibration_json"]))
        names = set(f.keys())
        if {"raw_counts", "raw_lut"} <= names:
            counts, lut = f["raw_counts"][:], f["raw_lut"][:]
            return lut[np.clip(counts, 0, len(lut) - 1)].astype("f4")
        if "raw_packed" in names:
            packed = f["raw_packed"][:].astype("f8")
            rad = np.where(
                packed == cal["fill_value"],
                np.nan,
                packed * cal["scale_factor"] + cal["add_offset"],
            )
            rad = np.where(rad > 0, rad, np.nan)
            return (
                (
                    cal["planck_fk2"]
                    / np.log(cal["planck_fk1"] / np.maximum(rad, cal["rad_floor"]) + 1.0)
                    - cal["planck_bc1"]
                )
                / cal["planck_bc2"]
            ).astype("f4")
    return None


def sha256(path: Path, limit: int = 64 << 20) -> str:
    """Hash the source granule so a stored frame traces to exact bytes.

    Capped, since hashing a 420MB granule in full costs more than converting it.
    """
    h = hashlib.sha256()
    n = 0
    targets = sorted(x for x in path.rglob("*") if x.is_file()) if path.is_dir() else [path]
    for f in targets:
        with open(f, "rb") as fh:
            while chunk := fh.read(1 << 20):
                if n + len(chunk) >= limit:
                    h.update(chunk[: limit - n])
                    return h.hexdigest()
                h.update(chunk)
                n += len(chunk)
    return h.hexdigest()


def read_index(path: Path) -> dict[str, dict[str, str]]:
    """Every recorded row, keyed by output filename.

    Later rows win, so a reprocessed frame updates rather than duplicating. A row with the
    wrong field count is dropped: an interrupted append leaves a partial line, and reading it
    would corrupt every downstream count.
    """
    if not path.exists():
        return {}
    rows: dict[str, dict[str, str]] = {}
    with path.open(newline="") as f:
        reader = csv.DictReader(f)
        for n, row in enumerate(reader, start=2):
            key = row.get("path")
            if not key or None in row or None in row.values():
                log.warning("%s line %d is malformed, ignoring", path.name, n)
                continue
            rows[key] = row
    return rows


def load_index(path: Path) -> set[str]:
    return set(read_index(path))


def _row(meta: FrameMeta) -> dict[str, object]:
    row = asdict(meta)
    row["path"] = Path(meta.path).name
    row["timestamp"] = meta.timestamp.isoformat()
    row["shape"] = f"{meta.shape[0]}x{meta.shape[1]}"
    row["geo_bounds"] = json.dumps(meta.geo_bounds) if meta.geo_bounds else ""
    row["attrs"] = json.dumps(meta.attrs, default=str)
    return row


def _fields(path: Path, rows: list[dict] | None = None) -> list[str]:
    """The file's columns, extended by any new ones, so published and local rows share a header."""
    head: list[str] = []
    if path.exists() and path.stat().st_size:
        with path.open(newline="") as f:
            head = next(csv.reader(f), [])
    extra = {k for r in rows or [] for k in r} | set(INDEX_FIELDS)
    return head + sorted(extra - set(head), key=lambda k: (k not in INDEX_FIELDS, k))


def _fields_on_disk(path: Path) -> list[str]:
    with path.open(newline="") as f:
        return next(csv.reader(f), [])


def append_index(meta: FrameMeta, path: Path) -> None:
    """Append one row, flushed before returning.

    Per granule, not at the end, so a killed session resumes. Rewriting is `rewrite_index`'s
    job; appending keeps this a single write.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists() or path.stat().st_size == 0
    fields = _fields(path)
    if not new and len(fields) > len(_fields_on_disk(path)):
        rewrite_index(path, read_index(path))
    with path.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, restval="", extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow(_row(meta))
        f.flush()
        os.fsync(f.fileno())


def rewrite_index(path: Path, rows: dict[str, dict[str, str]]) -> None:
    """Replace the index atomically: temp file, fsync, rename.

    Never truncates the live file, so an interrupt leaves the original intact.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    fields = _fields(path, list(rows.values()))
    with tmp.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, restval="", extrasaction="ignore")
        w.writeheader()
        for key in sorted(rows, key=lambda k: rows[k].get("timestamp", "")):
            w.writerow(rows[key])
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def compact_index(path: Path, frames_dir: Path | None = None) -> tuple[int, int]:
    """Deduplicate, and optionally drop rows whose frame is missing.

    Reading already keeps the last row per frame, so this only stops unbounded growth.
    """
    rows = read_index(path)
    before = len(rows)
    if frames_dir is not None:
        rows = {k: v for k, v in rows.items() if (frames_dir / k).exists()}
    lines = sum(1 for _ in path.open()) - 1 if path.exists() else 0
    if lines != len(rows):
        rewrite_index(path, rows)
    return len(rows), max(0, before - len(rows))


def _prune(target: Path) -> None:
    """Remove a fetched granule, file or segment directory."""
    if target.is_dir():
        shutil.rmtree(target, ignore_errors=True)
    else:
        target.unlink(missing_ok=True)


def ingest_window(
    sensor: str,
    start: datetime,
    end: datetime,
    raw_dir: Path,
    out_dir: Path,
    index_path: Path,
    window: str | None = None,
    token: str | None = None,
    limit: int | None = None,
    min_free_bytes: int = MIN_FREE_BYTES,
    max_stored_bytes: int | None = None,
    fetch_ahead: int = 2,
    list_workers: int = 12,
    segment_workers: int = 10,
    on_progress: Callable[[Progress], None] | None = None,
) -> Progress:
    """Fetch, convert, index and prune until the window is covered.

    Skips granules already in the index, halts below `min_free_bytes` rather than failing
    mid-write, and logs and skips a single granule's failure rather than ending the run.

    Two limits halt it on a granule boundary, leaving a valid index: `min_free_bytes` guards
    the host, `max_stored_bytes` caps this sensor's corpus so one wide window cannot claim the
    disk.

    `fetch_ahead` granules download while the current one is decoded, hiding network latency
    behind CPU work. It also bounds raw disk, since at most that many exist at once.
    """
    mod = SENSORS[sensor]
    out_dir.mkdir(parents=True, exist_ok=True)
    done = load_index(index_path)

    refs: list[GranuleRef] = list(
        mod.list_granules(start, end, sensor=sensor, workers=list_workers)
        if sensor.startswith("insat")
        else mod.list_granules(start, end, workers=list_workers)
    )
    if limit:
        refs = refs[:limit]
    p = Progress(total=len(refs), started=time.monotonic())
    log.info("%s: %d granules in %s .. %s", sensor, len(refs), start, end)

    todo: list[tuple[GranuleRef, Path, bool]] = []
    for ref in refs:
        out = out_dir / (Path(ref.filename).stem + STORE_SUFFIX)
        indexed = out.name in done
        if indexed and out.exists():
            p.skipped += 1
            continue
        if indexed:
            log.warning("%s is indexed but missing, re-fetching", out.name)
        todo.append((ref, out, indexed))
    if on_progress:
        on_progress(p)

    stored_total = sum(f.stat().st_size for f in out_dir.glob(f"*{STORE_SUFFIX}"))
    if max_stored_bytes:
        log.info(
            "%s holds %.2f GB of %.1f GB", out_dir.name, stored_total / 1e9, max_stored_bytes / 1e9
        )

    queue: deque[tuple[GranuleRef, Path, bool, Future[Path]]] = deque()
    remaining = iter(todo)
    halted = False

    with ThreadPoolExecutor(max_workers=max(1, fetch_ahead)) as pool:

        def fill() -> None:
            """Queue fetches up to the depth, while both limits allow it."""
            nonlocal halted
            nonlocal stored_total
            while not halted and len(queue) < max(1, fetch_ahead):
                free = shutil.disk_usage(out_dir).free
                if free < min_free_bytes:
                    log.warning(
                        "%.1f GB free, stopping below the %.1f GB floor",
                        free / 1e9,
                        min_free_bytes / 1e9,
                    )
                    halted = True
                    return
                if max_stored_bytes and stored_total >= max_stored_bytes:
                    log.warning(
                        "%s holds %.1f GB, at the %.1f GB ceiling, stopping",
                        out_dir.name,
                        stored_total / 1e9,
                        max_stored_bytes / 1e9,
                    )
                    halted = True
                    return
                item = next(remaining, None)
                if item is None:
                    return
                ref, out, indexed = item
                task = pool.submit(mod.fetch, ref, raw_dir, token=token, workers=segment_workers)
                queue.append((ref, out, indexed, task))

        fill()
        while queue:
            ref, out, indexed, future = queue.popleft()
            fetched: Path | None = None
            try:
                fetched = future.result()
                source_bytes = (
                    sum(f.stat().st_size for f in fetched.rglob("*") if f.is_file())
                    if fetched.is_dir()
                    else fetched.stat().st_size
                )
                bt, attrs = mod.read_bt(fetched)
                bounds = attrs.pop("geo_bounds", None)
                raw = attrs.pop("raw", None)
                calibration = attrs.pop("calibration", None)
                stats = describe(bt)
                source = {
                    "granule": Path(ref.filename).name,
                    "remote_id": getattr(ref, "remote_id", None),
                    "sha256_prefix": sha256(fetched),
                    "source_bytes": source_bytes,
                }
                stored = store(bt, out, raw=raw, calibration=calibration, source=source)
                attrs["source_sha256"] = source["sha256_prefix"]
                attrs["calibration"] = calibration
                attrs["stored_arrays"] = stored_arrays(out)
                attrs["calibration_reversible"] = bool(
                    calibration and calibration.get("reversible")
                )
                meta = FrameMeta(
                    sensor=sensor,
                    timestamp=ref.timestamp,
                    path=out,
                    source_bytes=source_bytes,
                    stored_bytes=stored,
                    stored_dtype=np.dtype(STORE_DTYPE).name,
                    window=window,
                    geo_bounds=tuple(bounds) if bounds else None,  # type: ignore[arg-type]
                    attrs=attrs,
                    **stats,
                )
                if indexed:
                    rows = read_index(index_path)
                    rows[out.name] = {k: str(v) for k, v in _row(meta).items()}
                    rewrite_index(index_path, rows)
                else:
                    append_index(meta, index_path)
                    done.add(out.name)
                p.done += 1
                p.source_bytes += source_bytes
                p.stored_bytes += stored
                stored_total += stored
            except Exception as exc:
                p.failed += 1
                out.unlink(missing_ok=True)
                log.error("%s failed: %s", ref.filename, exc)
            finally:
                if fetched is not None:
                    _prune(fetched)

            if on_progress:
                on_progress(p)
            else:
                log.info("%s", p.line(free_bytes=shutil.disk_usage(out_dir).free))
            fill()

    return p
