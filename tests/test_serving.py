"""Tests verifying Antara FastAPI serving and inference endpoints."""

from __future__ import annotations

import csv
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from antara.data.ingest import INDEX_FIELDS, store
from antara.serving.app import create_app
from antara.serving.inference import array_to_b64


def test_health_endpoint() -> None:
    app = create_app()
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["model_loaded"] is True
    assert "backend" in data
    assert "latency_baseline_ms" in data


def test_densify_pair_direct_arrays() -> None:
    app = create_app()
    client = TestClient(app)

    t0 = np.full((32, 32), 280.0, dtype=np.float32).tolist()
    t2 = np.full((32, 32), 290.0, dtype=np.float32).tolist()
    t1_gt = np.full((32, 32), 285.0, dtype=np.float32).tolist()

    payload = {
        "t0": t0,
        "t2": t2,
        "t1_target": t1_gt,
        "time_step": 0.5,
        "sensor": "goes19",
        "gap_min": 20,
    }
    resp = client.post("/v1/densify/pair", json=payload)
    assert resp.status_code == 200
    data = resp.json()

    assert data["synthesized"]["shape"] == [32, 32]
    assert "b64" in data["synthesized"]
    assert "stats" in data["synthesized"]
    assert data["metrics"] is not None
    assert "ssim" in data["metrics"]
    assert "l1_kelvin" in data["metrics"]
    assert data["sensor"] == "goes19"
    assert data["gap_min"] == 20
    assert data["model_version"]


def test_densify_pair_b64_arrays() -> None:
    app = create_app()
    client = TestClient(app)

    t0_arr = np.full((16, 16), 275.0, dtype=np.float32)
    t2_arr = np.full((16, 16), 285.0, dtype=np.float32)

    payload = {
        "t0_b64": array_to_b64(t0_arr),
        "t2_b64": array_to_b64(t2_arr),
        "shape": [16, 16],
    }
    resp = client.post("/v1/densify/pair", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["synthesized"]["shape"] == [16, 16]
    stats = data["synthesized"]["stats"]
    assert 270.0 <= stats["bt_mean"] <= 290.0


def test_interpolate_alias_works() -> None:
    app = create_app()
    client = TestClient(app)

    t0 = np.full((16, 16), 270.0, dtype=np.float32).tolist()
    t2 = np.full((16, 16), 280.0, dtype=np.float32).tolist()

    resp = client.post("/interpolate", json={"t0": t0, "t2": t2})
    assert resp.status_code == 200
    data = resp.json()
    assert data["synthesized"]["shape"] == [16, 16]


def test_densify_pair_shape_mismatch_fails() -> None:
    app = create_app()
    client = TestClient(app)

    t0 = np.full((16, 16), 280.0, dtype=np.float32).tolist()
    t2 = np.full((24, 24), 280.0, dtype=np.float32).tolist()

    resp = client.post("/v1/densify/pair", json={"t0": t0, "t2": t2})
    assert resp.status_code == 422


def test_densify_pair_rejects_out_of_range_bt() -> None:
    app = create_app()
    client = TestClient(app)

    t0 = np.full((16, 16), 280.0, dtype=np.float32).tolist()
    t2 = np.full((16, 16), 351.0, dtype=np.float32).tolist()

    resp = client.post("/interpolate", json={"t0": t0, "t2": t2})
    assert resp.status_code == 422
    assert "150" in resp.json()["detail"]


def test_densify_pair_requires_consecutive_timestamps() -> None:
    app = create_app()
    client = TestClient(app)
    t0 = np.full((8, 8), 280.0, dtype=np.float32).tolist()
    t2 = np.full((8, 8), 281.0, dtype=np.float32).tolist()
    timestamp = datetime(2026, 9, 10, tzinfo=UTC)

    resp = client.post(
        "/interpolate",
        json={
            "t0": t0,
            "t2": t2,
            "t0_timestamp": timestamp.isoformat(),
            "t2_timestamp": timestamp.isoformat(),
        },
    )
    assert resp.status_code == 422
    assert "after" in resp.json()["detail"]


def test_densify_pair_timestamp_resolves_gap_and_checks_requested_gap() -> None:
    app = create_app()
    client = TestClient(app)
    t0 = np.full((8, 8), 280.0, dtype=np.float32).tolist()
    t2 = np.full((8, 8), 281.0, dtype=np.float32).tolist()
    timestamp = datetime(2026, 9, 10, tzinfo=UTC)

    resp = client.post(
        "/interpolate",
        json={
            "t0": t0,
            "t2": t2,
            "t0_timestamp": timestamp.isoformat(),
            "t2_timestamp": datetime(2026, 9, 10, 0, 20, tzinfo=UTC).isoformat(),
            "gap_min": 30,
        },
    )
    assert resp.status_code == 422
    assert "gap_min" in resp.json()["detail"]


def test_skeleton_endpoints_respond() -> None:
    app = create_app()
    client = TestClient(app)

    # Series skeleton
    resp = client.post("/v1/densify/series", json={"sensor": "insat3ds", "export_netcdf": True})
    assert resp.status_code == 200
    assert resp.json()["status"] == "skeleton"


def test_densify_series_returns_15_minute_sequence() -> None:
    app = create_app()
    client = TestClient(app)
    base = datetime(2026, 9, 10, tzinfo=UTC)
    frames = [
        np.full((8, 8), 280.0, dtype=np.float32).tolist(),
        np.full((8, 8), 284.0, dtype=np.float32).tolist(),
        np.full((8, 8), 288.0, dtype=np.float32).tolist(),
    ]

    resp = client.post(
        "/v1/densify/series",
        json={
            "frames": frames,
            "timestamps": [
                base.isoformat(),
                datetime(2026, 9, 10, 0, 30, tzinfo=UTC).isoformat(),
                datetime(2026, 9, 10, 1, tzinfo=UTC).isoformat(),
            ],
            "sensor": "insat3ds",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["frame_count"] == 5
    assert data["cadence_min"] == 15
    assert len(data["timestamps"]) == 5
    assert len(data["frames_b64"]) == 5
    assert data["model_version"]


def test_batch_densify_requires_24_hours_and_exports_netcdf(tmp_path: Path) -> None:
    app = create_app()
    client = TestClient(app)
    base = datetime(2026, 9, 10, tzinfo=UTC)
    frames = [
        np.full((4, 4), 280.0 + index * 0.1, dtype=np.float32).tolist() for index in range(49)
    ]
    timestamps = [
        (base + (datetime(2026, 9, 10, 0, 30, tzinfo=UTC) - base) * index).isoformat()
        for index in range(49)
    ]
    output = tmp_path / "insat_24h.nc"

    resp = client.post(
        "/batch/densify",
        json={
            "frames": frames,
            "timestamps": timestamps,
            "sensor": "insat3ds",
            "output_path": str(output),
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["frame_count"] == 97
    assert data["cadence_min"] == 15
    assert data["requested_gap_min"] == 30
    assert data["model_version"]
    assert output.exists()


def test_batch_densify_rejects_non_24_hour_sequence() -> None:
    app = create_app()
    client = TestClient(app)
    base = datetime(2026, 9, 10, tzinfo=UTC)
    frames = [np.full((4, 4), 280.0, dtype=np.float32).tolist() for _ in range(3)]
    timestamps = [
        base.isoformat(),
        (base + (datetime(2026, 9, 10, 0, 30, tzinfo=UTC) - base)).isoformat(),
        (base + (datetime(2026, 9, 10, 1, tzinfo=UTC) - base)).isoformat(),
    ]

    resp = client.post(
        "/batch/densify",
        json={"frames": frames, "timestamps": timestamps, "sensor": "insat3ds"},
    )
    assert resp.status_code == 422
    assert "49" in resp.json()["detail"]


def test_densify_series_resolves_frames_from_index(tmp_path: Path) -> None:
    app = create_app()
    client = TestClient(app)
    frames_dir = tmp_path / "frames"
    frames_dir.mkdir()
    base = datetime(2026, 9, 10, tzinfo=UTC)
    rows = []
    for index, value in enumerate((280.0, 284.0, 288.0)):
        filename = f"frame-{index}.h5"
        store(np.full((8, 8), value, dtype=np.float32), frames_dir / filename)
        row = dict.fromkeys(INDEX_FIELDS, "")
        row.update(
            {
                "sensor": "insat3ds",
                "timestamp": datetime(
                    2026, 9, 10, index // 2, (index % 2) * 30, tzinfo=UTC
                ).isoformat(),
                "path": filename,
                "shape": "8x8",
            }
        )
        rows.append(row)
    index_path = frames_dir / "index.csv"
    with index_path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=INDEX_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    resp = client.post(
        "/v1/densify/series",
        json={
            "index_path": str(index_path),
            "timestamps": [
                base.isoformat(),
                datetime(2026, 9, 10, 0, 30, tzinfo=UTC).isoformat(),
                datetime(2026, 9, 10, 1, tzinfo=UTC).isoformat(),
            ],
            "sensor": "insat3ds",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["frame_count"] == 5


def test_densify_series_exports_netcdf(tmp_path: Path) -> None:
    app = create_app()
    client = TestClient(app)
    base = datetime(2026, 9, 10, tzinfo=UTC)
    output = tmp_path / "densified.nc"
    resp = client.post(
        "/v1/densify/series",
        json={
            "frames": [
                np.full((4, 4), 280.0, dtype=np.float32).tolist(),
                np.full((4, 4), 284.0, dtype=np.float32).tolist(),
            ],
            "timestamps": [base.isoformat(), datetime(2026, 9, 10, 0, 30, tzinfo=UTC).isoformat()],
            "export_netcdf": True,
            "output_path": str(output),
        },
    )
    assert resp.status_code == 200
    assert output.exists()
    assert resp.json()["netcdf_path"] == str(output)


def test_preview_animation_uses_index(tmp_path: Path) -> None:
    app = create_app()
    client = TestClient(app)
    frames_dir = tmp_path / "frames"
    frames_dir.mkdir()
    rows = []
    for index, value in enumerate((280.0, 284.0, 288.0)):
        filename = f"preview-{index}.h5"
        store(np.full((8, 8), value, dtype=np.float32), frames_dir / filename)
        row = dict.fromkeys(INDEX_FIELDS, "")
        row.update(
            {
                "sensor": "insat3ds",
                "timestamp": datetime(
                    2026, 9, 10, index // 2, (index % 2) * 30, tzinfo=UTC
                ).isoformat(),
                "path": filename,
            }
        )
        rows.append(row)
    index_path = frames_dir / "index.csv"
    with index_path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=INDEX_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    resp = client.get("/preview/animation", params={"index_path": str(index_path), "limit": 3})
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/gif"
    assert resp.content[:6] == b"GIF89a"

    resp = client.get(
        "/preview/animation",
        params={"index_path": str(index_path), "limit": 1, "format": "png"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert resp.content[:8] == b"\x89PNG\r\n\x1a\n"

    # Preview skeleton
    resp = client.get("/v1/visualize/preview?sensor=himawari9")
    assert resp.status_code == 200
    assert resp.json()["status"] == "skeleton"

    # Model info reports the served model even when the registry is unreachable
    resp = client.get("/v1/model/info")
    assert resp.status_code == 200
    assert resp.json()["serving"]["backend"]
