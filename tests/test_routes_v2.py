"""API contract v2: uploads, exports, richer metrics, links, health, activity and the model card.

Synthetic data only: the corpus fixture from test_routes_corpus (160x160 INSAT-like frames) and
the sqlite MLflow from test_routes_ops.
"""

from __future__ import annotations

import io
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import netCDF4
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from antara.config import get_settings
from antara.data.ingest import store
from antara.serving import registry, routes_platform, scoring, uploads
from antara.serving.routes_corpus import router as corpus_router
from antara.serving.routes_ops import router as ops_router
from antara.serving.routes_platform import router as platform_router
from antara.serving.routes_upload import router as upload_router
from test_routes_corpus import BASE, OFFSETS, SIZE, _frame, _iso, data_root  # noqa: F401
from test_routes_ops import MODEL, _reset, _seed_mlflow

METRIC_KEYS = {
    "l1_k",
    "mae_k",
    "rmse_k",
    "mse_k2",
    "psnr",
    "ssim",
    "dice_240k",
    "centroid_shift_px",
}


@pytest.fixture
def client(data_root: Path) -> TestClient:  # noqa: F811
    app = FastAPI()
    for r in (corpus_router, upload_router, ops_router, platform_router):
        app.include_router(r)
    return TestClient(app)


def _npz(arr: np.ndarray, key: str = "matrix", **extra: np.ndarray) -> bytes:
    buf = io.BytesIO()
    np.savez_compressed(buf, **{key: arr}, **extra)
    return buf.getvalue()


def _npy(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    np.save(buf, arr)
    return buf.getvalue()


def _h5(tmp: Path, arr: np.ndarray, name: str) -> bytes:
    path = tmp / name
    store(arr, path)
    return path.read_bytes()


# --------------------------------------------------------------------------- scoring


def test_scoring_identical_and_shifted_blob() -> None:
    a = _frame(0)
    same = scoring.score(a, a)
    assert same is not None and set(same) >= METRIC_KEYS
    assert same["mae_k"] == same["l1_k"] == 0.0
    assert same["mse_k2"] == 0.0 and same["dice_240k"] == 1.0
    assert same["centroid_shift_px"] == 0.0
    ssim_px = scoring.ssim_map(a, a)
    assert ssim_px is not None and ssim_px.shape == a.shape
    assert np.isnan(ssim_px[0, 50]) and np.nanmin(ssim_px) > 0.999

    yy, xx = np.mgrid[0:96, 0:96].astype(np.float32)

    def blob(cx: float) -> np.ndarray:
        return (290.0 - 80.0 * np.exp(-((xx - cx) ** 2 + (yy - 48) ** 2) / 50.0)).astype("f4")

    shift = scoring.centroid_shift_px(blob(30), blob(42))
    assert shift == pytest.approx(12.0, abs=0.01)
    assert scoring.dice_cold(blob(30), blob(42)) < 1.0
    warm = np.full_like(a, 290.0)
    assert scoring.centroid_shift_px(a, warm) is None
    assert scoring.dice_cold(warm, warm) == 1.0


# --------------------------------------------------------------------------- indexed + exports


def test_indexed_has_richer_metrics_and_ssim_map(client: TestClient) -> None:
    body = client.post(
        "/v1/interpolate/indexed",
        json={"sensor": "insat3ds", "t0": _iso(BASE), "gap_min": 60, "size": 128},
    ).json()
    assert body["source"] == "index"
    for which in ("model", "blend"):
        m = body["metrics"][which]
        assert set(m) >= METRIC_KEYS
        assert m["mae_k"] == m["l1_k"]
        assert m["mse_k2"] == pytest.approx(m["rmse_k"] ** 2, rel=0.01)
        assert 0.0 <= m["dice_240k"] <= 1.0
        assert m["centroid_shift_px"] is not None and m["centroid_shift_px"] >= 0
    img = body["images"]["ssim_map"]
    assert img["width"] == 128 and img["vmin_k"] == 0 and img["vmax_k"] == 1


def test_indexed_without_truth_has_no_ssim_map(client: TestClient) -> None:
    body = client.post(
        "/v1/interpolate/indexed",
        json={
            "sensor": "insat3ds",
            "t0": _iso(BASE + timedelta(minutes=90)),
            "gap_min": 60,
            "size": 128,
        },
    ).json()
    assert body["images"]["ssim_map"] is None


def test_interpolate_export_netcdf(client: TestClient, tmp_path: Path) -> None:
    r = client.post(
        "/v1/interpolate/export",
        json={"sensor": "insat3ds", "t0": _iso(BASE), "gap_min": 60, "size": 128},
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/x-netcdf"
    t1 = BASE + OFFSETS[1]
    assert f"antara_insat3ds_{t1:%Y%m%dT%H%M%S}Z.nc" in r.headers["content-disposition"]
    path = tmp_path / "out.nc"
    path.write_bytes(r.content)
    with netCDF4.Dataset(path) as ds:
        assert {"t0", "t1_pred", "t1_truth", "t2", "x", "y"} <= set(ds.variables)
        assert ds["t1_pred"].shape == (128, 128)
        assert ds["t1_pred"].units == "K"
        assert int(ds["y"][0]) == 16  # crop row on the full grid
        assert ds.Conventions.startswith("CF-")
        assert ds.model_version
        pred = np.ma.filled(ds["t1_pred"][:], np.nan)
        assert np.isfinite(pred).mean() > 0.9


def test_timeline_export_gif(client: TestClient) -> None:
    r = client.get(f"/v1/timeline/insat3ds/export?format=gif&count=4&size=128&start={_iso(BASE)}")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/gif"
    assert r.content[:6] in (b"GIF89a", b"GIF87a")
    img = Image.open(io.BytesIO(r.content))
    # 4 native frames, consecutive at the cadence: 00:00, 00:30, 01:00, 01:30 -> 3 interpolated.
    assert img.n_frames == 7


def test_timeline_export_netcdf(client: TestClient, tmp_path: Path) -> None:
    r = client.get(f"/v1/timeline/insat3ds/export?format=nc&count=6&size=128&start={_iso(BASE)}")
    assert r.status_code == 200, r.text
    path = tmp_path / "tl.nc"
    path.write_bytes(r.content)
    with netCDF4.Dataset(path) as ds:
        flags = list(ds["synthesized"][:])
        # 01:30 -> 02:30 is a missing granule, so that pair is not interpolated.
        assert flags == [0, 1, 0, 1, 0, 1, 0, 0, 1, 0]
        assert ds["brightness_temperature"].shape == (10, 128, 128)
        assert "gap 60 min" in ds.skipped_pairs
        times = netCDF4.num2date(ds["time"][:], ds["time"].units)
        assert times[1].minute == 15


def test_timeline_export_bad_format(client: TestClient) -> None:
    assert client.get("/v1/timeline/insat3ds/export?format=png").status_code == 422
    assert client.get("/v1/timeline/nope/export").status_code == 404


def test_timeline_after_refactor(client: TestClient) -> None:
    # Latest three local frames: 01:30, 02:30 (a granule missing between), 03:00.
    body = client.get("/v1/timeline/insat3ds?count=3&size=128").json()
    assert [f["kind"] for f in body["frames"]] == ["native", "native", "interpolated", "native"]
    assert len(body["skipped_pairs"]) == 1
    assert body["crop"]["size"] == 128


# --------------------------------------------------------------------------- inspect


def test_inspect_npz_npy_h5_nc(client: TestClient, tmp_path: Path) -> None:
    a = _frame(0)
    r = client.post(
        "/v1/frames/inspect", files={"file": ("scene.npz", _npz(a[:, :100], key="other"))}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["format"] == "npz" and body["variable"] == "other"
    assert body["shape"] == [SIZE, 100]
    # 180 K is INSAT's space floor, NaN even when the sensor is unknown.
    assert body["nan_fraction"] > 0 and body["bt_min"] > 180.0
    assert body["valid_bt_range"] is True and body["sensor_guess"] is None

    body = client.post(
        "/v1/frames/inspect",
        files={"file": ("x.npz", _npz(np.zeros(3), key="a", matrix=a))},
    ).json()
    assert body["variable"] == "matrix"

    body = client.post("/v1/frames/inspect", files={"file": ("x.npy", _npy(a))}).json()
    assert body["format"] == "npy" and body["dtype"] == "float32"

    name = "3SIMG_09SEP2026_1630_L1B_STD_V01R00.h5"
    body = client.post("/v1/frames/inspect", files={"file": (name, _h5(tmp_path, a, name))}).json()
    assert body["format"] == "h5" and body["variable"] == "matrix"
    assert body["sensor_guess"] == "insat3ds"
    assert body["timestamp_guess"] == "2026-09-09T16:30:00Z"

    nc = tmp_path / "bt.nc"
    with netCDF4.Dataset(nc, "w") as ds:
        ds.createDimension("y", SIZE)
        ds.createDimension("x", SIZE)
        ds.createVariable("lat", "f4", ("y", "x"))[:] = 0.0
        ds.createVariable("TIR1", "f4", ("y", "x"))[:] = a
    body = client.post("/v1/frames/inspect", files={"file": ("bt.nc", nc.read_bytes())}).json()
    assert body["format"] == "nc" and body["variable"] == "TIR1"
    assert body["bt_max"] == pytest.approx(float(a.max()), abs=0.01)


def test_inspect_counts_are_flagged(client: TestClient) -> None:
    counts = np.arange(64 * 64, dtype=np.uint16).reshape(64, 64) % 1024
    body = client.post("/v1/frames/inspect", files={"file": ("c.npy", _npy(counts))}).json()
    assert body["valid_bt_range"] is False
    assert body["dtype"] == "uint16"


def test_inspect_bad_inputs(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    bad = client.post("/v1/frames/inspect", files={"file": ("x.txt", b"hello world")})
    assert bad.status_code == 422
    one_d = client.post("/v1/frames/inspect", files={"file": ("x.npy", _npy(np.ones(10)))})
    assert one_d.status_code == 422
    empty = client.post("/v1/frames/inspect", files={"file": ("x.npy", b"")})
    assert empty.status_code == 422
    monkeypatch.setattr(uploads, "MAX_UPLOAD_BYTES", 1000)
    big = client.post("/v1/frames/inspect", files={"file": ("x.npy", _npy(_frame(0)))})
    assert big.status_code == 413


# --------------------------------------------------------------------------- upload interpolate


def test_upload_roundtrip_npz(client: TestClient) -> None:
    r = client.post(
        "/v1/interpolate/upload",
        files={
            "t0": ("a.npz", _npz(_frame(0))),
            "t2": ("c.npz", _npz(_frame(2))),
            "t1": ("b.npz", _npz(_frame(1))),
        },
        data={"size": "128", "gap_min": "30", "include_arrays": "true", "center": "80,80"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "upload"
    assert (body["t0"], body["t1"], body["t2"]) == ("a.npz", "b.npz", "c.npz")
    assert body["gap_min"] == 30
    assert body["crop"] == {"row": 16, "col": 16, "size": 128, "frame_shape": [SIZE, SIZE]}
    assert set(body["metrics"]["model"]) >= METRIC_KEYS
    assert body["images"]["ssim_map"] is not None
    assert body["arrays"]["t1_pred"]["width"] == 128
    assert body["inputs"]["t1"]["shape"] == [SIZE, SIZE]


def test_upload_roundtrip_h5_without_truth(client: TestClient, tmp_path: Path) -> None:
    n0 = "3SIMG_09SEP2026_1630_L1B_STD_V01R00.h5"
    n2 = "3SIMG_09SEP2026_1730_L1B_STD_V01R00.h5"
    r = client.post(
        "/v1/interpolate/upload",
        files={
            "t0": (n0, _h5(tmp_path, _frame(0), n0)),
            "t2": (n2, _h5(tmp_path, _frame(2), n2)),
        },
        data={"size": "128"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["t1"] is None and body["metrics"] == {"model": None, "blend": None}
    assert body["images"]["t1_truth"] is None and body["images"]["ssim_map"] is None
    assert body["sensor"] == "insat3ds"
    assert body["inputs"]["t0"]["timestamp_guess"] == "2026-09-09T16:30:00Z"


def test_upload_shape_mismatch_and_bad_fields(client: TestClient) -> None:
    files = {"t0": ("a.npy", _npy(_frame(0))), "t2": ("b.npy", _npy(_frame(1)[:, :150]))}
    assert client.post("/v1/interpolate/upload", files=files).status_code == 422
    ok = {"t0": ("a.npy", _npy(_frame(0))), "t2": ("b.npy", _npy(_frame(1)))}
    assert client.post("/v1/interpolate/upload", files=ok, data={"size": "64"}).status_code == 422
    assert (
        client.post("/v1/interpolate/upload", files=ok, data={"sensor": "meteosat"}).status_code
        == 404
    )
    assert (
        client.post("/v1/interpolate/upload", files=ok, data={"center": "a,b"}).status_code == 422
    )
    counts = {"t0": ("a.npy", _npy(np.ones((160, 160)))), "t2": ok["t2"]}
    assert client.post("/v1/interpolate/upload", files=counts).status_code == 422


# --------------------------------------------------------------------------- links + health


def test_links(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTARA_MLFLOW_PUBLIC_URL", "https://mlflow.example.org/")
    monkeypatch.setenv("ANTARA_GRAFANA_PUBLIC_URL", "")
    get_settings.cache_clear()
    body = client.get("/v1/links").json()
    assert body == {
        "mlflow": "https://mlflow.example.org",
        "grafana": None,
        "repo": "https://github.com/adityabavadekar/antara",
        "api_docs": "/docs",
    }


def test_health_unset_and_unreachable(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    routes_platform.clear_cache()
    monkeypatch.delenv("ANTARA_PROMETHEUS_URL", raising=False)
    get_settings.cache_clear()
    body = client.get("/v1/monitoring/health").json()
    assert body["available"] is False and "not set" in body["reason"]

    monkeypatch.setenv("ANTARA_PROMETHEUS_URL", "http://127.0.0.1:9")
    get_settings.cache_clear()
    start = time.perf_counter()
    body = client.get("/v1/monitoring/health").json()
    assert time.perf_counter() - start < 6.0
    assert body["available"] is False and "unreachable" in body["reason"]
    routes_platform.clear_cache()


def test_health_with_prometheus(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    routes_platform.clear_cache()
    monkeypatch.setenv("ANTARA_PROMETHEUS_URL", "http://prom.test:9090")
    monkeypatch.setenv("ANTARA_GRAFANA_PUBLIC_URL", "https://grafana.example.org")
    get_settings.cache_clear()
    answers = {
        "request_rate_rps": [{"value": [0, "0.42"]}],
        "error_rate": [{"value": [0, "NaN"]}],  # 0/0 with no traffic
        "latency_p50_ms": [{"value": [0, "38.04"]}],
        "latency_p99_ms": [],
        "inference_p95_ms": [{"value": [0, "640"]}],
        "uptime_s": [{"value": [0, "5400.7"]}],
        "served_model_version": [
            {"metric": {"model_version": "antara-interpolator:v1"}, "value": [0, "3"]}
        ],
    }
    by_query = {q: answers[k] for k, q in routes_platform.QUERIES.items()}
    calls: list[str] = []

    def fake(base: str, promql: str) -> list:
        calls.append(promql)
        return by_query[promql]

    monkeypatch.setattr(routes_platform, "_query", fake)
    body = client.get("/v1/monitoring/health").json()
    assert body == {
        "available": True,
        "window": "5m",
        "request_rate_rps": 0.42,
        "error_rate": None,
        "latency_p50_ms": 38.0,
        "latency_p99_ms": None,
        "inference_p95_ms": 640.0,
        "uptime_s": 5401,
        "served_model_version": "antara-interpolator:v1",
        "grafana_url": "https://grafana.example.org",
    }
    n = len(calls)
    client.get("/v1/monitoring/health")
    assert len(calls) == n  # cached
    routes_platform.clear_cache()


# --------------------------------------------------------------------------- MLflow-backed


@pytest.fixture(scope="module")
def mlflow_v2(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, str]:
    root = tmp_path_factory.mktemp("mlflow_v2")
    uri = f"sqlite:///{root}/mlflow.db"
    return uri, _seed_mlflow(uri, root / "artifacts")


@pytest.fixture
def ml_client(
    mlflow_v2: tuple[str, str], client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", mlflow_v2[0])
    monkeypatch.setenv("ANTARA_MLFLOW_EXPERIMENT", "antara")
    monkeypatch.setenv("ANTARA_MODEL_NAME", MODEL)
    monkeypatch.setenv("ANTARA_MODEL_ALIAS", "champion")
    monkeypatch.setenv("ANTARA_MLFLOW_PUBLIC_URL", "https://mlflow.example.org")
    _reset()
    yield client
    _reset()


def test_activity_feed(ml_client: TestClient, mlflow_v2: tuple[str, str]) -> None:
    body = ml_client.get("/v1/activity?limit=50").json()
    assert body["available"] is True
    items = body["items"]
    kinds = {i["kind"] for i in items}
    assert kinds == {"run", "model_version", "alias"}
    stamps = [i["t"] for i in items if i["t"]]
    assert stamps == sorted(stamps, reverse=True)
    assert all(t.endswith("Z") for t in stamps)
    run = next(i for i in items if i["title"] == "e1-all-sensors finished")
    assert run["status"] == "ok"
    assert run["detail"] == "test SSIM 0.880 · group sensors"
    assert run["link"].startswith("https://mlflow.example.org/#/experiments/")
    assert run["link"].endswith(f"/runs/{mlflow_v2[1]}")
    running = next(i for i in items if i["title"].startswith("e5-running"))
    assert running["status"] == "running"
    mv = next(i for i in items if i["kind"] == "model_version")
    assert mv["link"] == f"https://mlflow.example.org/#/models/{MODEL}/versions/1"
    alias = next(i for i in items if i["kind"] == "alias")
    assert alias["title"] == "@champion → v1"
    assert len(ml_client.get("/v1/activity?limit=2").json()["items"]) == 2


def test_model_info_card(ml_client: TestClient, mlflow_v2: tuple[str, str]) -> None:
    body = ml_client.get("/v1/model/info").json()
    card = body["card"]
    assert card["intended_use"] and card["out_of_scope"]
    assert card["promotion_floor"] == {
        "metric": "ssim",
        "min_value": None,
        "require_no_sensor_regression": True,
        "require_approval_tag": True,
    }
    comp = {c["sensor"]: c for c in card["data_composition"]}
    assert comp["insat3ds"]["train_window"] == "2026-09-02/2026-09-08"
    assert comp["insat3ds"]["frames"] is None  # not logged by the seeded run: unknown, not 0
    per = {(r["sensor"], r["gap_min"]): r for r in card["per_sensor"]}
    assert per[("insat3ds", 60)] == {
        "sensor": "insat3ds",
        "gap_min": 60,
        "ssim": 0.87,
        "l1_k": 2.0,
        "blend_ssim": 0.80,
        "blend_l1_k": 2.5,
    }
    modes = " ".join(card["known_failure_modes"])
    assert "insat3ds at 60 min" in modes  # the weakest key, from the logged numbers
    assert "himawari9" in modes  # no test metrics logged -> said so
    run_id = mlflow_v2[1]
    assert body["mlflow_run_url"].endswith(f"/runs/{run_id}")
    assert body["mlflow_model_url"] == f"https://mlflow.example.org/#/models/{MODEL}/versions/1"


def test_mlflow_unreachable_activity_and_card(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:9")
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_TIMEOUT", "1")
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")
    _reset()
    try:
        start = time.perf_counter()
        act = client.get("/v1/activity").json()
        info = client.get("/v1/model/info").json()
        assert time.perf_counter() - start < 10.0
        assert act["available"] is False and act["items"] == [] and act["reason"]
        card = info["card"]
        assert card["per_sensor"] == []
        assert card["known_failure_modes"][0].startswith("Unknown:")
        assert info["mlflow_run_url"] is None and info["mlflow_model_url"] is None
    finally:
        _reset()
        registry.clear_cache()


def test_activity_time_format_helper() -> None:
    ms = int(datetime(2026, 9, 1, tzinfo=UTC).timestamp() * 1000)
    assert registry._iso_z(ms) == "2026-09-01T00:00:00Z"
