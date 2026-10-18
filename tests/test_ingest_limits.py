"""Index durability in the ingest loop."""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

import numpy as np

from antara.data.ingest import INDEX_FIELDS, compact_index, read_index, store
from antara.data.types import FrameMeta


def meta(name: str, ts: datetime, out: Path) -> FrameMeta:
    return FrameMeta(
        sensor="goes19",
        timestamp=ts,
        path=out,
        shape=(4, 4),
        bt_min=200.0,
        bt_max=300.0,
        bt_mean=260.0,
        bt_std=10.0,
        nan_fraction=0.0,
        cloud_fraction_240k=0.1,
        cloud_fraction_260k=0.2,
        source_bytes=1000,
        stored_bytes=400,
        stored_dtype="float16",
        window="test",
    )


def test_store_roundtrip(tmp_path: Path) -> None:
    """float16 on disk, and the byte count is what the index records."""
    import h5py

    bt = np.full((8, 8), 273.15, dtype="f4")
    dst = tmp_path / "f.h5"
    n = store(bt, dst)
    assert n > 0 and dst.exists()
    with h5py.File(dst, "r") as z:
        assert z["matrix"].dtype == np.float16
        assert np.allclose(z["matrix"][:], 273.15, atol=0.01)


def test_malformed_line_is_dropped(tmp_path: Path) -> None:
    """A truncated append would otherwise corrupt every downstream count."""
    p = tmp_path / "index.csv"
    with p.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=INDEX_FIELDS)
        w.writeheader()
        row = dict.fromkeys(INDEX_FIELDS, "")
        row["path"] = "good.npz"
        row["timestamp"] = "2026-04-18T00:00:00+00:00"
        w.writerow(row)
        f.write("goes19,2026-04-18T00:10:00+00:00,truncated.npz,4x4\n")

    rows = read_index(p)
    assert set(rows) == {"good.npz"}


def test_later_row_wins(tmp_path: Path) -> None:
    """A reprocessed frame updates its row rather than duplicating it."""
    p = tmp_path / "index.csv"
    with p.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=INDEX_FIELDS)
        w.writeheader()
        for mean in ("260.0", "271.5"):
            row = dict.fromkeys(INDEX_FIELDS, "")
            row["path"] = "a.npz"
            row["timestamp"] = "2026-04-18T00:00:00+00:00"
            row["bt_mean"] = mean
            w.writerow(row)

    rows = read_index(p)
    assert len(rows) == 1
    assert rows["a.npz"]["bt_mean"] == "271.5"


def test_compact_drops_rows_for_missing_frames(tmp_path: Path) -> None:
    """A frame deleted off disk leaves the index, or every count overstates the corpus."""
    frames = tmp_path / "frames"
    frames.mkdir()
    (frames / "kept.npz").write_bytes(b"x")

    p = frames / "index.csv"
    with p.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=INDEX_FIELDS)
        w.writeheader()
        for name in ("kept.npz", "gone.npz"):
            row = dict.fromkeys(INDEX_FIELDS, "")
            row["path"] = name
            row["timestamp"] = "2026-04-18T00:00:00+00:00"
            w.writerow(row)

    kept, removed = compact_index(p, frames_dir=frames)
    assert (kept, removed) == (1, 1)
    assert set(read_index(p)) == {"kept.npz"}


def test_append_to_a_published_index_keeps_every_row(tmp_path: Path) -> None:
    from antara.data.ingest import append_index

    index = tmp_path / "index.csv"
    published = ["sensor", "timestamp", "path", "shape", "reversible", "granule"]
    with index.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=published)
        w.writeheader()
        w.writerow(
            dict(
                zip(
                    published,
                    ["goes19", "2026-09-08T10:00:00+00:00", "a.h5", "4x4", "True", "g"],
                    strict=True,
                )
            )
        )
    append_index(meta("b.h5", datetime(2026, 10, 1, 10), tmp_path / "b.h5"), index)
    rows = read_index(index)
    assert set(rows) == {"a.h5", "b.h5"}
    assert rows["a.h5"]["granule"] == "g" and rows["b.h5"]["stored_dtype"] == "float16"
    assert compact_index(index) == (2, 0)
