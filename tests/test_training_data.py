"""Tests for the training frame cache, triplet splits and crop sampling."""

from __future__ import annotations

import csv
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import h5py
import numpy as np
import pytest
import torch

from antara.training.config import TrainConfig
from antara.training.data import (
    FrameCache,
    TrainCropDataset,
    TripletIndex,
    build_frame_cache,
    fixed_eval_set,
    sample_crop,
    train_loader,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
CADENCE = {"goes19": 10, "insat3ds": 30}
GOES_MISSING = T0 + timedelta(minutes=10 * 30)


def _write_cache(root: Path, frames: dict[str, dict[datetime, np.ndarray]]) -> None:
    manifest: dict[str, list[dict[str, object]]] = {}
    for sensor, by_ts in frames.items():
        (root / sensor).mkdir(parents=True, exist_ok=True)
        manifest[sensor] = []
        for ts in sorted(by_ts):
            path = root / sensor / f"{ts.isoformat().replace(':', '')}.npy"
            np.save(path, by_ts[ts].astype(np.float16))
            manifest[sensor].append(
                {"timestamp": ts.isoformat(), "path": str(path), "shape": list(by_ts[ts].shape)}
            )
    (root / "manifest.json").write_text(json.dumps(manifest))


def _scene(rng: np.random.Generator, size: int = 64) -> np.ndarray:
    return rng.uniform(200.0, 300.0, (size, size))


@pytest.fixture
def cfg(tmp_path: Path) -> TrainConfig:
    rng = np.random.default_rng(0)
    goes = {
        T0 + timedelta(minutes=10 * i): _scene(rng)
        for i in range(60)
        if T0 + timedelta(minutes=10 * i) != GOES_MISSING
    }
    insat = {T0 + timedelta(minutes=30 * i): _scene(rng) for i in range(40)}
    _write_cache(tmp_path, {"goes19": goes, "insat3ds": insat})
    return TrainConfig(
        run_name="test",
        sensors=("goes19", "insat3ds"),
        gaps=(20, 40, 60),
        cadence_min=CADENCE,
        crop_size=32,
        batch_size=4,
        num_workers=0,
        cache_dir=tmp_path,
    )


@pytest.fixture
def cache(cfg: TrainConfig) -> FrameCache:
    return FrameCache(cfg.cache_dir)


@pytest.fixture
def index(cache: FrameCache, cfg: TrainConfig) -> TripletIndex:
    return TripletIndex(cache, cfg)


def _members(t0: datetime, gap: int) -> list[datetime]:
    return [t0 + k * timedelta(minutes=gap / 2) for k in range(3)]


def test_cache_timestamps_sorted_and_tz_aware(cache: FrameCache) -> None:
    ts = cache.timestamps("goes19")
    assert ts == sorted(ts) and len(ts) == 59
    assert all(t.tzinfo is not None for t in ts)
    assert GOES_MISSING not in ts
    assert cache.frame("goes19", ts[0]).shape == (64, 64)


def test_triplets_never_span_missing_frame(index: TripletIndex, cache: FrameCache) -> None:
    have = set(cache.timestamps("goes19"))
    for split in index.splits.values():
        for (sensor, gap), trips in split.items():
            if sensor != "goes19":
                continue
            for t0 in trips:
                members = _members(t0, gap)
                assert GOES_MISSING not in members
                assert set(members) <= have


def test_indivisible_gaps_skipped(index: TripletIndex) -> None:
    keys = set(index.splits["train"])
    assert ("insat3ds", 20) not in keys
    assert ("insat3ds", 40) not in keys
    assert ("insat3ds", 60) in keys
    assert {("goes19", 20), ("goes19", 40), ("goes19", 60)} <= keys


def test_no_triplet_crosses_split_boundary(index: TripletIndex, cfg: TrainConfig) -> None:
    lineage = index.lineage()
    for sensor in cfg.sensors:
        windows = {
            split: [
                datetime.fromisoformat(x) for x in lineage[f"{sensor}.{split}_window"].split("/")
            ]
            for split in ("train", "val", "test")
        }
        for split, keyed in index.splits.items():
            lo, hi = windows[split]
            for (s, gap), trips in keyed.items():
                if s != sensor:
                    continue
                for t0 in trips:
                    members = _members(t0, gap)
                    assert all(lo <= m for m in members)
                    assert all(m <= hi if split == "test" else m < hi for m in members)
    assert lineage["goes19.frames"] == "59"
    assert lineage["insat3ds.frames"] == "40"
    assert sum(len(v) for v in index.splits["val"].values()) > 0
    assert sum(len(v) for v in index.splits["test"].values()) > 0


def test_counts_and_table_match_splits(index: TripletIndex) -> None:
    counts = index.counts()
    for split, keyed in index.splits.items():
        table = index.table(split)
        assert list(table.columns) == ["sensor", "gap_min", "t0", "t1", "t2"]
        assert len(table) == sum(len(v) for v in keyed.values())
        for (sensor, gap), trips in keyed.items():
            assert counts[f"triplets_{split}_{sensor}_gap{gap}"] == len(trips)
            rows = table[(table.sensor == sensor) & (table.gap_min == gap)]
            assert list(rows.t0) == [t.isoformat() for t in trips]
    row = index.table("train").iloc[0]
    gap = timedelta(minutes=int(row.gap_min))
    assert datetime.fromisoformat(row.t2) - datetime.fromisoformat(row.t0) == gap


def test_sample_crop_shape_and_normalization(cache: FrameCache, cfg: TrainConfig) -> None:
    crop = sample_crop(cache, "goes19", T0, 20, np.random.default_rng(0), cfg)
    assert crop is not None
    assert crop.shape == (3, 32, 32) and crop.dtype == np.float32
    assert crop.min() >= (200.0 - 180.0) / 150.0 - 1e-3
    assert crop.max() <= (300.0 - 180.0) / 150.0 + 1e-3


def test_sample_crop_rejects_nan_and_insat_floor(tmp_path: Path) -> None:
    good = np.full((64, 64), 250.0)
    holed = good.copy()
    holed[30:34, 30:34] = np.nan
    floor = good.copy()
    floor[30:34, 30:34] = 180.0
    ts = [T0 + timedelta(minutes=30 * i) for i in range(3)]
    _write_cache(
        tmp_path,
        {
            "goes19": dict(zip(ts, [good, holed, good], strict=True)),
            "insat3ds": dict(zip(ts, [good, good, floor], strict=True)),
            "insat3dr": {t: np.full((64, 64), 180.0) for t in ts},
        },
    )
    cfg = TrainConfig(
        run_name="t", sensors=("goes19",), gaps=(60,), cadence_min=CADENCE, crop_size=32
    )
    cache = FrameCache(tmp_path)
    rng = np.random.default_rng(1)
    # The hole sits at the centre, which every in-bounds 32 px crop of a 64 px frame covers.
    assert sample_crop(cache, "goes19", T0, 60, rng, cfg) is None
    assert sample_crop(cache, "insat3ds", T0, 60, rng, cfg) is None
    assert sample_crop(cache, "insat3dr", T0, 60, rng, cfg) is None


def test_fixed_eval_set_deterministic(
    cache: FrameCache, index: TripletIndex, cfg: TrainConfig
) -> None:
    a = fixed_eval_set(cache, index, cfg, "val", per_key=3, seed=7)
    b = fixed_eval_set(cache, index, cfg, "val", per_key=3, seed=7)
    assert a.keys() == b.keys() and a
    for key in a:
        assert a[key].shape[1:] == (3, 32, 32) and a[key].shape[0] <= 3
        assert torch.equal(a[key], b[key])
    c = fixed_eval_set(cache, index, cfg, "val", per_key=3, seed=8)
    assert any(not torch.equal(a[k], c[k]) for k in a)


def test_train_dataset_shapes_and_sensors(
    cache: FrameCache, index: TripletIndex, cfg: TrainConfig
) -> None:
    only_insat = cfg.with_overrides(train_sensors=("insat3ds",))
    it = iter(TrainCropDataset(cache, index, only_insat, epoch_seed=0))
    for _ in range(10):
        crop, gap = next(it)
        assert crop.shape == (3, 32, 32) and crop.dtype == torch.float32
        assert crop.is_contiguous()
        assert gap == 60

    x, gaps = next(iter(train_loader(cache, index, cfg, epoch_seed=1)))
    assert x.shape == (4, 3, 32, 32) and x.dtype == torch.float32
    assert gaps.shape == (4,) and set(gaps.tolist()) <= {20, 40, 60}


def test_train_dataset_seeded_by_epoch(
    cache: FrameCache, index: TripletIndex, cfg: TrainConfig
) -> None:
    def first(epoch: int) -> torch.Tensor:
        return next(iter(TrainCropDataset(cache, index, cfg, epoch_seed=epoch)))[0]

    assert torch.equal(first(3), first(3))
    assert not torch.equal(first(3), first(4))


def _write_granule(path: Path, counts: np.ndarray, lut: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as f:
        f.create_dataset("raw_counts", data=counts.astype(np.uint16))
        f.create_dataset("raw_lut", data=lut.astype(np.float32))
        f.attrs["calibration_json"] = json.dumps({"reversible": True})


def test_build_frame_cache(tmp_path: Path) -> None:
    root = tmp_path / "input"
    lut = np.linspace(180.0, 330.0, 1024)
    counts = np.full((8, 8), 500)
    counts[0, :] = 0  # INSAT off-disk: the LUT's 180 K floor
    stamps = [T0 + timedelta(minutes=30 * i) for i in range(3)]
    for sensor in ("insat3ds", "goes19"):
        rows = []
        for i, ts in enumerate(stamps):
            rel = f"{sensor}_{i}.h5"
            if sensor == "goes19" and i == 2:
                (root / f"antara-{sensor}-frames" / "frames").mkdir(parents=True, exist_ok=True)
                (root / f"antara-{sensor}-frames" / "frames" / rel).write_bytes(b"corrupt")
            else:
                _write_granule(root / f"antara-{sensor}-frames" / "frames" / rel, counts, lut)
            rows.append({"sensor": sensor, "timestamp": ts.isoformat(), "path": rel})
        with (root / f"antara-{sensor}-frames" / "index.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["sensor", "timestamp", "path"])
            w.writeheader()
            w.writerows(rows)

    cfg = TrainConfig(
        run_name="t",
        sensors=("insat3ds", "goes19"),
        gaps=(60,),
        cadence_min=CADENCE,
        cache_dir=tmp_path / "cache",
    )
    manifest_path = build_frame_cache(cfg, root, workers=2)
    manifest = json.loads(manifest_path.read_text())
    assert [f["timestamp"] for f in manifest["insat3ds"]] == [t.isoformat() for t in stamps]
    assert len(manifest["goes19"]) == 2  # corrupt granule skipped
    assert manifest["goes19"][0]["shape"] == [4, 4]

    cache = FrameCache(cfg.cache_dir)
    insat = np.asarray(cache.frame("insat3ds", stamps[0]), dtype=np.float32)
    assert insat.dtype == np.float32 and cache.frame("insat3ds", stamps[0]).dtype == np.float16
    assert np.isnan(insat[0]).all() and np.isfinite(insat[1:]).all()
    goes = np.asarray(cache.frame("goes19", stamps[0]), dtype=np.float32)
    assert np.isfinite(goes).all()  # 180 K is valid outside INSAT

    npy = Path(manifest["insat3ds"][0]["path"])
    mtime = npy.stat().st_mtime_ns
    assert build_frame_cache(cfg, root, workers=1) == manifest_path
    assert npy.stat().st_mtime_ns == mtime
    assert json.loads(manifest_path.read_text()) == manifest
