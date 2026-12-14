from __future__ import annotations

import base64
import csv
import time
from collections.abc import Iterator
from pathlib import Path

import h5py
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from antara.config import get_settings
from antara.data.ingest import INDEX_FIELDS
from antara.serving import registry, routes_ops, telemetry
from antara.serving.routes_ops import router

MODEL = "antara-interpolator"
SHAPE = (64, 64)


def _frame(seed: int, offdisk: bool = True) -> np.ndarray:
    rng = np.random.default_rng(seed)
    bt = rng.normal(280.0, 15.0, SHAPE).astype(np.float32)
    if offdisk:
        bt[:8, :] = 180.0  # INSAT's LUT value for space
    return bt


def _write_index(folder: Path) -> None:
    """Five frames: three old, two in the far future (new since any training run); three local."""
    folder.mkdir(parents=True)
    stamps = [
        "2020-01-01T00:00:00+00:00",
        "2020-01-01T00:30:00+00:00",
        "2020-01-01T01:00:00+00:00",
        "2099-01-01T00:00:00+00:00",
        "2099-01-01T00:30:00+00:00",
    ]
    with (folder / "index.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=INDEX_FIELDS, extrasaction="ignore")
        w.writeheader()
        for i, ts in enumerate(stamps):
            bt = _frame(i)
            name = f"frame_{i}.h5"
            if i < 3:
                with h5py.File(folder / name, "w") as h:
                    h.create_dataset("matrix", data=bt.astype(np.float16))
            w.writerow(
                {
                    "sensor": "insat3ds",
                    "timestamp": ts,
                    "path": name,
                    "shape": "64x64",
                    "bt_min": float(bt.min()),
                    "bt_max": float(bt.max()),
                    "bt_mean": float(bt.mean()),
                    "bt_std": float(bt.std()),
                    "nan_fraction": 0.0,
                    "cloud_fraction_240k": float((bt < 240.0).mean()),
                    "cloud_fraction_260k": float((bt < 260.0).mean()),
                }
            )


def _seed_mlflow(uri: str, artifacts: Path) -> str:
    from mlflow import MlflowClient

    c = MlflowClient(tracking_uri=uri)
    exp = c.create_experiment("antara", artifact_location=artifacts.as_uri())

    base = c.create_run(
        exp, run_name="baseline-linear-blend", tags={"model": "linear-blend", "group": "baseline"}
    )
    for k, v in {
        "test/ssim_mean": 0.81,
        "test/ssim_insat3ds_gap60": 0.80,
        "test/l1_k_insat3ds_gap60": 2.5,
    }.items():
        c.log_metric(base.info.run_id, k, v)
    c.set_terminated(base.info.run_id)

    run = c.create_run(
        exp,
        run_name="e1-all-sensors",
        tags={
            "model": "GapUNet",
            "group": "sensors",
            "train_sensors": "goes19,himawari9,insat3ds",
            "best_epoch": "9",
            "git_sha": "abc1234",
            "insat3ds.train_window": "2026-09-02/2026-09-08",
            "mlflow.note.content": "All sensors, all gaps.",
        },
    )
    rid = run.info.run_id
    c.log_param(rid, "lr", "0.002")
    metrics = {
        "test/ssim_mean": 0.88,
        "test/l1_k_mean": 1.9,
        "test/psnr_mean": 34.5,
        "test/dice_240k_mean": 0.80,
        "test/loss_total": 0.3,
        "test/ssim_insat3ds_gap60": 0.87,
        "test/l1_k_insat3ds_gap60": 2.0,
        "test/l1_k_gain_insat3ds_gap60": 0.5,
        "test/ssim_goes19_gap20": 0.93,
        "test_baseline/ssim_insat3ds_gap60": 0.80,
        "test_baseline/l1_k_insat3ds_gap60": 2.5,
        "val/ssim": 0.9,
    }
    for k, v in metrics.items():
        c.log_metric(rid, k, v)
    c.set_terminated(rid)

    # Neither a running run nor an EDA run belongs in the evaluation list.
    running = c.create_run(exp, run_name="e5-running", tags={"model": "GapUNet"})
    c.log_metric(running.info.run_id, "test/ssim_mean", 0.1)
    eda = c.create_run(exp, run_name="eda-dataset-profile", tags={"group": "eda", "model": "none"})
    c.set_terminated(eda.info.run_id)

    c.create_registered_model(MODEL)
    mv = c.create_model_version(MODEL, source=f"runs:/{rid}/model", run_id=rid)
    c.set_registered_model_alias(MODEL, "champion", mv.version)
    return rid


@pytest.fixture(scope="module")
def mlflow_db(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, str]:
    root = tmp_path_factory.mktemp("mlflow")
    uri = f"sqlite:///{root}/mlflow.db"
    return uri, _seed_mlflow(uri, root / "artifacts")


def _reset() -> None:
    get_settings.cache_clear()
    registry.clear_cache()
    routes_ops.clear_caches()
    telemetry.clear()


@pytest.fixture
def client(
    mlflow_db: tuple[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    uri, _ = mlflow_db
    _write_index(tmp_path / "frames" / "insat3ds")
    monkeypatch.setenv("MLFLOW_TRACKING_URI", uri)
    monkeypatch.setenv("ANTARA_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("ANTARA_MLFLOW_EXPERIMENT", "antara")
    monkeypatch.setenv("ANTARA_MODEL_NAME", MODEL)
    monkeypatch.setenv("ANTARA_MODEL_ALIAS", "champion")
    _reset()
    app = FastAPI()
    app.include_router(router)
    yield TestClient(app)
    monkeypatch.undo()
    _reset()


def test_evaluation_runs(client: TestClient, mlflow_db: tuple[str, str]) -> None:
    data = client.get("/v1/evaluation/runs").json()
    assert data["available"] is True
    assert data["experiment"] == "antara"
    assert [r["name"] for r in data["runs"]] == ["e1-all-sensors"]
    run = data["runs"][0]
    assert run["run_id"] == mlflow_db[1]
    assert run["group"] == "sensors"
    assert run["model"] == "GapUNet"
    assert run["note"] == "All sensors, all gaps."
    assert run["best_epoch"] == "9"
    assert run["test"] == {
        "ssim_mean": 0.88,
        "l1_k_mean": 1.9,
        "psnr_mean": 34.5,
        "dice_240k_mean": 0.80,
    }
    keys = {(k["sensor"], k["gap_min"]): k for k in run["per_key"]}
    assert set(keys) == {("goes19", 20), ("insat3ds", 60)}
    insat = keys[("insat3ds", 60)]
    assert insat["ssim"] == 0.87
    assert insat["l1_k"] == 2.0
    assert insat["l1_k_gain"] == 0.5
    assert insat["blend_ssim"] == 0.80
    assert insat["blend_l1_k"] == 2.5
    base = data["baseline"]
    assert base["name"] == "baseline-linear-blend"
    assert base["per_key"] == [{"sensor": "insat3ds", "gap_min": 60, "ssim": 0.80, "l1_k": 2.5}]


def test_model_info_with_registered_champion(
    client: TestClient, mlflow_db: tuple[str, str]
) -> None:
    data = client.get("/v1/model/info").json()
    assert data["available"] is True
    assert data["name"] == MODEL
    assert data["alias"] == "champion"
    assert {"backend", "device", "latency_baseline_ms", "checkpoint"} <= set(data["serving"])
    reg = data["registry"]
    assert reg["version"] == "1"
    assert reg["run_id"] == mlflow_db[1]
    assert reg["run_name"] == "e1-all-sensors"
    assert reg["params"] == {"lr": "0.002"}
    assert reg["metrics"]["test/ssim_mean"] == 0.88
    assert "val/ssim" not in reg["metrics"]
    assert data["registry_reason"] is None
    [v] = data["versions"]
    assert v["aliases"] == ["champion"]
    assert v["status"] == "READY"
    assert v["test_ssim_mean"] == 0.88
    assert v["test_l1_k_mean"] == 1.9
    assert data["lineage"] == {
        "git_sha": "abc1234",
        "insat3ds.train_window": "2026-09-02/2026-09-08",
        "train_sensors": "goes19,himawari9,insat3ds",
    }


def test_model_info_unregistered_model(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTARA_MODEL_NAME", "no-such-model")
    get_settings.cache_clear()
    data = client.get("/v1/model/info").json()
    assert data["available"] is True
    assert data["registry"] is None
    assert "not registered" in data["registry_reason"]
    assert data["versions"] == []


def test_model_info_missing_alias(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTARA_MODEL_ALIAS", "challenger")
    get_settings.cache_clear()
    data = client.get("/v1/model/info").json()
    assert data["registry"] is None
    assert "challenger" in data["registry_reason"]
    assert len(data["versions"]) == 1


def test_monitoring_status_without_traffic(client: TestClient, mlflow_db: tuple[str, str]) -> None:
    data = client.get("/v1/monitoring/status").json()
    assert data["available"] is True
    by = {s["sensor"]: s for s in data["sensors"]}
    insat = by["insat3ds"]
    assert insat["requests"] == 0
    assert insat["live"] is None
    assert insat["reference"]["frames"] == 5
    assert insat["reference"]["space_masked"] is True
    # Space (8 of 64 rows) is measured on a local frame and taken out of the index stats.
    assert insat["reference"]["offdisk_fraction"] == pytest.approx(0.125, abs=1e-3)
    assert insat["reference"]["bt_mean_k"] == pytest.approx(280.0, abs=1.0)
    assert by["goes19"]["reference"] is None
    retrain = data["retrain"]
    assert retrain["trigger"] is False
    assert retrain["new_frames"] == 2
    assert retrain["min_new_frames"] == 2000
    assert retrain["last_training_run"]["run_id"] == mlflow_db[1]
    assert retrain["last_training_run"]["name"] == "e1-all-sensors"
    assert retrain["days_since_last_run"] is not None
    assert retrain["reason"] == "no drift; 2 new frames since last training run"


def test_monitoring_status_live_drift(client: TestClient) -> None:
    for _ in range(3):
        telemetry.record_inference("insat3ds", np.full(SHAPE, 230.0, np.float32))
    data = client.get("/v1/monitoring/status").json()
    insat = next(s for s in data["sensors"] if s["sensor"] == "insat3ds")
    assert insat["requests"] == 3
    assert insat["last_request"] is not None
    assert insat["live"]["bt_mean_k"] == pytest.approx(230.0)
    assert insat["drifted"] is True
    assert {t["name"] for t in insat["tests"]} == {"bt_mean_z", "cloud_fraction_z"}
    retrain = data["retrain"]
    assert retrain["trigger"] is False  # drift, but only 2 new frames
    assert "insat3ds/bt_mean_z" in retrain["reason"]
    assert "2 new frames" in retrain["reason"]


def test_live_drift_is_exported_to_prometheus(client: TestClient) -> None:
    from prometheus_client import CollectorRegistry, generate_latest

    from antara.serving.metrics import _DriftCollector

    for _ in range(3):
        telemetry.record_inference("insat3ds", np.full(SHAPE, 230.0, np.float32))
    reg = CollectorRegistry()
    reg.register(_DriftCollector())
    text = generate_latest(reg).decode()
    assert 'antara_drift_detected{sensor="insat3ds"} 1.0' in text
    assert 'antara_drift_window_predictions{sensor="insat3ds"} 3.0' in text
    assert 'antara_drift_statistic{sensor="insat3ds",test="bt_mean_z"}' in text


def _b64(a: np.ndarray) -> str:
    return base64.b64encode(np.ascontiguousarray(a, dtype="<f4").tobytes()).decode()


def test_drift_check_same_distribution(client: TestClient) -> None:
    frame = _frame(10)
    resp = client.post(
        "/v1/drift/check",
        json={"sensor": "insat3ds", "frame_b64": _b64(frame), "shape": list(SHAPE)},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["available"] is True
    assert data["reference"]["frames"] == 5
    assert data["reference"]["psi_reference_frames"] == 3
    # Space pixels are masked, not counted as a 180 K scene.
    assert data["current"]["nan_fraction"] == pytest.approx(0.125)
    tests = {t["name"]: t for t in data["tests"]}
    assert set(tests) == {"bt_mean_z", "cloud_fraction_z", "psi_bt"}
    assert tests["psi_bt"]["threshold"] == 0.2
    assert tests["bt_mean_z"]["threshold"] == 3.0
    assert data["drifted"] is False


def test_drift_check_shifted_frame_drifts(client: TestClient) -> None:
    frame = (_frame(11) - 40.0).tolist()
    data = client.post("/v1/drift/check", json={"sensor": "insat3ds", "frame": frame}).json()
    tests = {t["name"]: t for t in data["tests"]}
    assert tests["bt_mean_z"]["drifted"] is True
    assert tests["psi_bt"]["drifted"] is True
    assert data["drifted"] is True


def test_drift_check_no_local_frames_omits_psi(client: TestClient, tmp_path: Path) -> None:
    for p in (tmp_path / "frames" / "insat3ds").glob("*.h5"):
        p.unlink()
    routes_ops.clear_caches()
    data = client.post(
        "/v1/drift/check", json={"sensor": "insat3ds", "frame": _frame(12).tolist()}
    ).json()
    assert data["available"] is True
    assert [t["name"] for t in data["tests"]] == ["bt_mean_z", "cloud_fraction_z"]
    assert "no local frames" in data["psi_reason"]


def test_drift_check_no_index(client: TestClient) -> None:
    resp = client.post("/v1/drift/check", json={"sensor": "goes19", "frame": [[280.0, 281.0]]})
    assert resp.status_code == 200
    assert resp.json()["available"] is False
    assert "no index" in resp.json()["reason"]


@pytest.mark.parametrize(
    "body",
    [
        {"sensor": "insat3ds"},
        {"sensor": "insat3ds", "frame_b64": _b64(np.zeros((4, 4)))},
        {"sensor": "insat3ds", "frame_b64": _b64(np.zeros((4, 4))), "shape": [5, 5]},
        {"sensor": "insat3ds", "frame_b64": "not base64!", "shape": [1, 1]},
        {"sensor": "insat3ds", "frame": [[1.0, 2.0], [3.0]]},
    ],
)
def test_drift_check_bad_input_422(client: TestClient, body: dict) -> None:
    assert client.post("/v1/drift/check", json=body).status_code == 422


def test_drift_check_unknown_sensor_404(client: TestClient) -> None:
    resp = client.post("/v1/drift/check", json={"sensor": "meteosat", "frame": [[280.0]]})
    assert resp.status_code == 404


def test_mlflow_unreachable_is_fast_and_honest(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:9")
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_TIMEOUT", "1")
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")
    _reset()
    start = time.perf_counter()
    runs = client.get("/v1/evaluation/runs")
    info = client.get("/v1/model/info")
    status = client.get("/v1/monitoring/status")
    elapsed = time.perf_counter() - start
    assert elapsed < 10.0
    assert runs.status_code == info.status_code == status.status_code == 200
    assert runs.json()["available"] is False
    assert runs.json()["runs"] == []
    assert "MLflow" in runs.json()["reason"]
    assert info.json()["registry"] is None
    assert info.json()["registry_reason"]
    retrain = status.json()["retrain"]
    assert retrain["last_training_run"] is None
    assert retrain["new_frames"] == 5
    assert "counting every indexed frame" in retrain["reason"]
    # Cached failure: the second round does not touch the network.
    start = time.perf_counter()
    assert client.get("/v1/evaluation/runs").json()["available"] is False
    assert time.perf_counter() - start < 0.5
