"""Geolocation reaches the index, or a stored frame is anonymous pixels."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from antara.data.ingest import INDEX_FIELDS, _row
from antara.data.types import FrameMeta


def frame(tmp_path: Path, bounds: tuple[float, float, float, float] | None) -> dict:
    meta = FrameMeta(
        sensor="goes19",
        timestamp=__import__("datetime").datetime(2025, 11, 26, tzinfo=__import__("datetime").UTC),
        path=tmp_path / "f.npz",
        shape=(4, 4),
        bt_min=200.0,
        bt_max=300.0,
        bt_mean=260.0,
        bt_std=10.0,
        nan_fraction=0.2,
        cloud_fraction_240k=0.1,
        cloud_fraction_260k=0.2,
        source_bytes=100,
        stored_bytes=40,
        stored_dtype="float16",
        geo_bounds=bounds,
    )
    return _row(meta)


def test_bounds_serialise_as_json(tmp_path: Path) -> None:
    row = frame(tmp_path, (-156.3, -81.3, 6.3, 81.3))
    assert json.loads(row["geo_bounds"]) == [-156.3, -81.3, 6.3, 81.3]


def test_missing_bounds_is_empty_not_null(tmp_path: Path) -> None:
    """An empty string keeps the CSV field count right; `None` breaks `read_index`."""
    assert frame(tmp_path, None)["geo_bounds"] == ""


def test_bounds_survive_a_csv_round_trip(tmp_path: Path) -> None:
    p = tmp_path / "index.csv"
    with p.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=INDEX_FIELDS)
        w.writeheader()
        w.writerow(frame(tmp_path, (-156.3, -81.3, 6.3, 81.3)))

    back = next(iter(csv.DictReader(p.open())))
    w_, s_, e_, n_ = json.loads(back["geo_bounds"])
    assert w_ < e_ and s_ < n_
