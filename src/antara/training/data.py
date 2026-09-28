"""Cached frames, chronological triplet splits, and the crops the model trains and evaluates on.

Frames are calibrated once into float16 `.npy` files and read memory-mapped, so a training
step costs a page-cache read rather than an HDF5 decode.
"""

from __future__ import annotations

import csv
import json
import logging
import multiprocessing as mp
import warnings
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch.utils.data import DataLoader, IterableDataset, get_worker_info

from antara.data.ingest import load_frame
from antara.training.config import TrainConfig

log = logging.getLogger(__name__)

Key = tuple[str, int]  # (sensor, gap_min)

SPLITS = ("train", "val", "test")
# 2 km sensors are pooled to INSAT's ~4 km so every sensor trains at a comparable resolution.
DEFAULT_POOL = {"goes19": 2, "himawari9": 2}
CROP_ATTEMPTS = 20
CENTRAL_LO, CENTRAL_HI = 0.12, 0.88


def _parse_ts(value: str) -> datetime:
    ts = datetime.fromisoformat(value)
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


def _convert(
    job: tuple[str, str, str], cfg: TrainConfig, input_root: Path, pool: dict[str, int]
) -> tuple[str, str, str, list[int]] | None:
    sensor, ts, rel = job
    out = cfg.cache_dir / sensor / f"{ts.replace(':', '')}.npy"
    if out.exists():
        return sensor, ts, str(out), list(np.load(out, mmap_mode="r").shape)
    try:
        bt = load_frame(input_root / f"antara-{sensor}-frames" / "frames" / rel)
    except Exception as exc:
        log.warning("skipping %s %s: %s", sensor, ts, exc)
        return None
    valid = (bt >= cfg.valid_min_k) & (bt <= cfg.valid_max_k)
    if sensor.startswith("insat"):
        # INSAT's LUT maps off-disk space to exactly its 180 K floor instead of NaN.
        valid &= bt > cfg.norm_min_k
    bt = np.where(valid, bt, np.nan)
    k = pool.get(sensor, 1)
    if k > 1:
        h, w = (bt.shape[0] // k) * k, (bt.shape[1] // k) * k
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN off-disk blocks
            bt = np.nanmean(bt[:h, :w].reshape(h // k, k, w // k, k), axis=(1, 3))
    tmp = out.with_suffix(".part.npy")
    np.save(tmp, bt.astype(np.float16))
    tmp.replace(out)
    return sensor, ts, str(out), list(bt.shape)


def build_frame_cache(
    cfg: TrainConfig, input_root: Path, pool: dict[str, int] | None = None, workers: int = 4
) -> Path:
    """Calibrate every frame once into `cfg.cache_dir/<sensor>/<timestamp>.npy` and a manifest.

    Existing `.npy` files are reused, so an interrupted build resumes. A corrupt granule is
    logged and skipped rather than ending the build. Returns the manifest path.
    """
    pool = DEFAULT_POOL if pool is None else pool
    jobs: list[tuple[str, str, str]] = []
    for sensor in cfg.sensors:
        index = input_root / f"antara-{sensor}-frames" / "index.csv"
        if not index.exists():
            log.warning("%s has no index at %s, skipping", sensor, index)
            continue
        (cfg.cache_dir / sensor).mkdir(parents=True, exist_ok=True)
        with index.open(newline="") as f:
            jobs += [(sensor, r["timestamp"], r["path"]) for r in csv.DictReader(f)]

    convert = partial(_convert, cfg=cfg, input_root=input_root, pool=pool)
    if workers > 1:
        # forkserver, not fork: torch has started threads, and forking those can deadlock.
        # Windows has neither, only spawn.
        method = "forkserver" if "forkserver" in mp.get_all_start_methods() else "spawn"
        with mp.get_context(method).Pool(workers) as p:
            results = list(p.imap_unordered(convert, jobs, chunksize=2))
    else:
        results = [convert(job) for job in jobs]

    manifest: dict[str, list[dict[str, object]]] = {s: [] for s in cfg.sensors}
    for res in results:
        if res:
            sensor, ts, path, shape = res
            manifest[sensor].append(
                {"timestamp": _parse_ts(ts).isoformat(), "path": path, "shape": shape}
            )
    for frames in manifest.values():
        frames.sort(key=lambda f: _parse_ts(str(f["timestamp"])))
    out = cfg.cache_dir / "manifest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest))
    tmp.replace(out)
    log.info("frame cache: %s", {s: len(v) for s, v in manifest.items()})
    return out


class FrameCache:
    """Cached frames by sensor and timestamp, opened memory-mapped on every read.

    No open memmaps are held: ~1000 of them exhausted the 1024 open-file limit on Kaggle and
    broke CUDA init, and the page cache makes re-opening cheap.
    """

    def __init__(self, cache_dir: Path) -> None:
        self.cache_dir = cache_dir
        manifest = json.loads((cache_dir / "manifest.json").read_text())
        self._paths: dict[str, dict[datetime, str]] = {
            sensor: {_parse_ts(f["timestamp"]): f["path"] for f in frames}
            for sensor, frames in manifest.items()
        }

    def timestamps(self, sensor: str) -> list[datetime]:
        return sorted(self._paths.get(sensor, {}))

    def frame(self, sensor: str, ts: datetime) -> np.ndarray:
        return np.load(self._paths[sensor][ts], mmap_mode="r")


class TripletIndex:
    """Triplets per (sensor, gap), split chronologically per sensor.

    A triplet belongs to a split only when all three frames lie inside its window, so no
    evaluation target is ever a frame the model trained on.
    """

    def __init__(self, cache: FrameCache, cfg: TrainConfig) -> None:
        self.splits: dict[str, dict[Key, list[datetime]]] = {s: {} for s in SPLITS}
        self._lineage: dict[str, str] = {}
        r_train, r_val, _ = cfg.split_ratios
        for sensor in cfg.sensors:
            ts = cache.timestamps(sensor)
            n = len(ts)
            self._lineage[f"{sensor}.frames"] = str(n)
            windows: list[tuple[str, datetime, datetime, bool]] = []
            if n:
                cut_val = ts[min(int(n * r_train), n - 1)]
                cut_test = ts[min(int(n * (r_train + r_val)), n - 1)]
                windows = [
                    ("train", ts[0], cut_val, False),
                    ("val", cut_val, cut_test, False),
                    ("test", cut_test, ts[-1], True),
                ]
                for name, lo, hi, _closed in windows:
                    self._lineage[f"{sensor}.{name}_window"] = f"{lo.isoformat()}/{hi.isoformat()}"
            have = set(ts)
            for gap in cfg.gaps:
                if (gap / 2) % cfg.cadence_min[sensor]:
                    continue
                d = timedelta(minutes=gap / 2)
                trips = [t for t in ts if t + d in have and t + 2 * d in have]
                for name in SPLITS:
                    self.splits[name][(sensor, gap)] = []
                for name, lo, hi, closed in windows:
                    self.splits[name][(sensor, gap)] = [
                        t
                        for t in trips
                        if lo <= t and (t + 2 * d <= hi if closed else t + 2 * d < hi)
                    ]

    def lineage(self) -> dict[str, str]:
        return dict(self._lineage)

    def counts(self) -> dict[str, int]:
        return {
            f"triplets_{split}_{sensor}_gap{gap}": len(trips)
            for split in SPLITS
            for (sensor, gap), trips in self.splits[split].items()
        }

    def table(self, split: str) -> pd.DataFrame:
        rows = []
        for (sensor, gap), trips in self.splits[split].items():
            d = timedelta(minutes=gap / 2)
            rows += [
                {
                    "sensor": sensor,
                    "gap_min": gap,
                    "t0": t.isoformat(),
                    "t1": (t + d).isoformat(),
                    "t2": (t + 2 * d).isoformat(),
                }
                for t in trips
            ]
        return pd.DataFrame(rows, columns=["sensor", "gap_min", "t0", "t1", "t2"])


def sample_crop(
    cache: FrameCache,
    sensor: str,
    t0: datetime,
    gap: int,
    rng: np.random.Generator,
    cfg: TrainConfig,
) -> np.ndarray | None:
    """A normalized float32 `[3, S, S]` crop (T0, T1, T2), or None if no clean one was found.

    Positions stay within the central 12-88% of the disk, where limb distortion is mild.
    """
    size = cfg.crop_size
    d = timedelta(minutes=gap / 2)
    frames = [cache.frame(sensor, t0 + k * d) for k in range(3)]
    h, w = frames[0].shape
    if h < size or w < size:
        return None
    y_lo, x_lo = min(int(h * CENTRAL_LO), h - size), min(int(w * CENTRAL_LO), w - size)
    y_hi, x_hi = (
        max(y_lo + 1, int(h * CENTRAL_HI) - size),
        max(x_lo + 1, int(w * CENTRAL_HI) - size),
    )
    insat = sensor.startswith("insat")
    for _ in range(CROP_ATTEMPTS):
        y, x = int(rng.integers(y_lo, y_hi)), int(rng.integers(x_lo, x_hi))
        stack = np.stack(
            [np.asarray(f[y : y + size, x : x + size], dtype=np.float32) for f in frames]
        )
        if not np.isfinite(stack).all():
            continue
        if insat and (stack <= cfg.norm_min_k).any():
            continue
        return (stack - cfg.norm_min_k) / cfg.norm_range_k
    return None


class TrainCropDataset(IterableDataset):
    """Endless `(crop [3, S, S], gap)` samples from the train split of the trained sensors.

    Seeded by (run seed, epoch, worker), so epochs differ and workers never repeat each other.
    """

    def __init__(
        self, cache: FrameCache, index: TripletIndex, cfg: TrainConfig, epoch_seed: int
    ) -> None:
        self.cache, self.cfg, self.epoch_seed = cache, cfg, epoch_seed
        self.trips = {
            key: trips
            for key, trips in index.splits["train"].items()
            if key[0] in cfg.trained_sensors and trips
        }
        self.keys = sorted(self.trips)
        if not self.keys:
            raise ValueError(f"no train triplets for sensors {cfg.trained_sensors}")

    def __iter__(self) -> Iterator[tuple[torch.Tensor, int]]:
        info = get_worker_info()
        rng = np.random.default_rng([self.cfg.seed, self.epoch_seed, info.id if info else 0])
        cfg = self.cfg
        while True:
            sensor, gap = self.keys[int(rng.integers(len(self.keys)))]
            trips = self.trips[(sensor, gap)]
            crop = sample_crop(
                self.cache, sensor, trips[int(rng.integers(len(trips)))], gap, rng, cfg
            )
            if crop is None:
                continue
            if cfg.augment_hflip and rng.random() < 0.5:
                crop = crop[:, :, ::-1]
            if cfg.augment_time_reversal and rng.random() < 0.5:
                crop = crop[::-1]  # T2 -> T0 is still a valid triplet at t = 0.5
            yield torch.from_numpy(np.ascontiguousarray(crop)), gap


def train_loader(
    cache: FrameCache, index: TripletIndex, cfg: TrainConfig, epoch_seed: int
) -> DataLoader:
    """Batches of `(Tensor[B, 3, S, S], Tensor[B])` crops and gaps in minutes."""
    return DataLoader(
        TrainCropDataset(cache, index, cfg, epoch_seed),
        batch_size=cfg.batch_size,
        num_workers=cfg.num_workers,
        pin_memory=torch.cuda.is_available(),
    )


def fixed_eval_set(
    cache: FrameCache,
    index: TripletIndex,
    cfg: TrainConfig,
    split: str,
    per_key: int,
    seed: int,
) -> dict[Key, torch.Tensor]:
    """Identical crops on every call, so epochs and runs are scored on the same pixels.

    The rng is re-seeded per key so adding a sensor or gap does not move another key's crops.
    """
    out: dict[Key, torch.Tensor] = {}
    for key, trips in index.splits[split].items():
        if not trips:
            continue
        rng = np.random.default_rng(seed)
        pick = trips[:: max(1, len(trips) // per_key)][:per_key]
        crops = [
            c for t in pick if (c := sample_crop(cache, key[0], t, key[1], rng, cfg)) is not None
        ]
        if crops:
            out[key] = torch.from_numpy(np.stack(crops))
    return out
