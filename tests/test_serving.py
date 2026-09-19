"""Tests verifying Antara FastAPI serving and inference endpoints."""

from __future__ import annotations

import numpy as np
from fastapi.testclient import TestClient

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


def test_skeleton_endpoints_respond() -> None:
    app = create_app()
    client = TestClient(app)

    # Series skeleton
    resp = client.post("/v1/densify/series", json={"sensor": "insat3ds", "export_netcdf": True})
    assert resp.status_code == 200
    assert resp.json()["status"] == "skeleton"

    # Preview skeleton
    resp = client.get("/v1/visualize/preview?sensor=himawari9")
    assert resp.status_code == 200
    assert resp.json()["status"] == "skeleton"

    # Model info skeleton
    resp = client.get("/v1/model/info")
    assert resp.status_code == 200
    assert resp.json()["status"] == "skeleton"
