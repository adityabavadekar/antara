from __future__ import annotations

import base64
import csv
import os
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from antara.config import get_params, get_settings
from antara.data.ingest import store
from antara.serving import cache, corpus, telemetry
from antara.serving.render import render_png
from antara.serving.routes_corpus import router

# Header of the real frames/<sensor>/index.csv.
HEADER = [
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
    "reversible",
    "source_sha256",
    "granule",
]

SIZE = 160
BASE = datetime(2026, 9, 10, 0, 0, tzinfo=UTC)
# insat3ds, 30-min cadence: 02:00 is a missing granule, 03:30 is indexed but not copied
# locally, and 00:30 carries 20 s of jitter that must still match within the tolerance.
OFFSETS = [
    timedelta(minutes=0),
    timedelta(minutes=30, seconds=20),
    timedelta(minutes=60),
    timedelta(minutes=90),
    timedelta(minutes=150),
    timedelta(minutes=180),
    timedelta(minutes=210),
]
NOT_LOCAL = {6}


def _frame(i: int) -> np.ndarray:
    """A warm gradient with a cold blob drifting right, plus INSAT's 180 K space corner."""
    yy, xx = np.mgrid[0:SIZE, 0:SIZE].astype(np.float32)
    bt = 300.0 - 0.2 * yy
    cx = 40 + 4 * i
    bt -= 70.0 * np.exp(-((xx - cx) ** 2 + (yy - 80) ** 2) / (2 * 12.0**2))
    bt[:8, :8] = 180.0
    return bt.astype(np.float32)


def _iso(t: datetime) -> str:
    return t.isoformat().replace("+00:00", "Z")


@pytest.fixture
def data_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    d = tmp_path / "frames" / "insat3ds"
    d.mkdir(parents=True)
    rows = []
    for i, off in enumerate(OFFSETS):
        t = BASE + off
        name = f"insat_{i}.h5"
        bt = _frame(i)
        if i not in NOT_LOCAL:
            store(bt, d / name)
        rows.append(
            {
                "sensor": "insat3ds",
                "timestamp": t.isoformat(),
                "path": name,
                "shape": f"{SIZE}x{SIZE}",
                "bt_min": "180.0",
                "bt_max": f"{bt.max()}",
                "bt_mean": f"{250.0 + i}",
                "bt_std": "20.0",
                "nan_fraction": "0.0",
                "cloud_fraction_240k": "0.1",
                "cloud_fraction_260k": "0.2",
                "source_bytes": "1000",
                "stored_bytes": "100",
                "reversible": "False",
                "source_sha256": "x",
                "granule": name,
            }
        )
    with (d / "index.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=HEADER)
        w.writeheader()
        w.writerows(rows)

    monkeypatch.setenv("ANTARA_DATA_ROOT", str(tmp_path))
    # The decoded-frame disk cache lands under outputs_root; keep it inside the test's tmp.
    monkeypatch.setenv("ANTARA_OUTPUTS_ROOT", str(tmp_path / "outputs"))
    monkeypatch.delenv("ANTARA_REDIS_URL", raising=False)
    get_settings.cache_clear()
    get_params.cache_clear()
    corpus.clear_caches()
    cache.reset()
    telemetry.clear()
    yield tmp_path
    get_settings.cache_clear()
    get_params.cache_clear()
    corpus.clear_caches()
    cache.reset()
    telemetry.clear()


@pytest.fixture
def client(data_root: Path) -> TestClient:
    from antara.serving import runs

    app = FastAPI()
    app.include_router(router)
    app.include_router(runs.router)
    return TestClient(app)


def _decode(img: dict) -> np.ndarray:
    return np.asarray(Image.open(BytesIO(base64.b64decode(img["png_b64"]))).convert("RGBA"))


def test_coverage_counts(client: TestClient) -> None:
    r = client.get("/v1/corpus/coverage")
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is True
    by = {s["sensor"]: s for s in body["sensors"]}

    s = by["insat3ds"]
    assert s["available"] is True
    assert s["cadence_min"] == 30
    assert s["frames"] == 7
    assert s["frames_local"] == 6
    assert s["first"] == _iso(BASE)
    assert s["last"] == _iso(BASE + timedelta(minutes=210))
    assert s["span_hours"] == 3.5
    assert s["expected_frames"] == 8
    assert s["missing_frames"] == 1
    assert s["completeness"] == pytest.approx(7 / 8, abs=1e-3)
    assert len(s["gaps"]) == 1
    assert s["gaps"][0]["minutes"] == 60.0 and s["gaps"][0]["missing"] == 1
    # 20 and 40 min have no truth slot at a 30-min cadence, so they are omitted.
    assert s["triplets_by_gap"] == {"60": 3}
    # Space (180 K in INSAT's index stats) is removed, so the mean is above the raw 253.0 K.
    assert s["space_corrected"] is True and s["bt_mean_k"] > 253.0
    assert len(s["series"]) == 7
    assert set(s["series"][0]) == {"t", "bt_mean_k", "cloud_fraction_240k"}

    assert by["goes19"]["available"] is False
    assert "reason" in by["goes19"]


def test_coverage_without_any_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTARA_DATA_ROOT", str(tmp_path / "empty"))
    get_settings.cache_clear()
    get_params.cache_clear()
    corpus.clear_caches()
    try:
        app = FastAPI()
        app.include_router(router)
        body = TestClient(app).get("/v1/corpus/coverage").json()
        assert body["available"] is False
        assert body["reason"]
    finally:
        get_settings.cache_clear()


def test_frames_and_pairs(client: TestClient) -> None:
    r = client.get("/v1/frames/insat3ds")
    assert r.status_code == 200
    body = r.json()
    assert body["cadence_min"] == 30
    assert [f["local"] for f in body["frames"]] == [True] * 6 + [False]
    assert body["frames"][1]["t"] == _iso(BASE + OFFSETS[1])
    pairs = [(p["t0"], p["gap_min"], p["has_truth"]) for p in body["pairs"]]
    assert pairs == [
        (_iso(BASE), 60, True),
        (_iso(BASE + OFFSETS[1]), 60, True),
        (_iso(BASE + timedelta(minutes=90)), 60, False),
    ]
    assert len(client.get("/v1/frames/insat3ds?limit=2").json()["frames"]) == 2
    assert client.get("/v1/frames/insat3ds?limit=0").status_code == 422


def test_frames_missing_index_and_unknown_sensor(client: TestClient) -> None:
    body = client.get("/v1/frames/goes19").json()
    assert body["available"] is False and body["frames"] == [] and body["pairs"] == []
    assert client.get("/v1/frames/nope").status_code == 404


def test_interpolate_indexed_with_truth(client: TestClient) -> None:
    r = client.post(
        "/v1/interpolate/indexed",
        # Exact 00:30 must match the 00:30:20 frame within the tolerance.
        json={"sensor": "insat3ds", "t0": "2026-09-10T00:30:00Z", "gap_min": 60, "size": 128},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["t0"] == _iso(BASE + OFFSETS[1])
    assert body["t1"] == _iso(BASE + OFFSETS[2])
    assert body["t2"] == _iso(BASE + OFFSETS[3])
    assert body["crop"] == {"row": 16, "col": 16, "size": 128, "frame_shape": [SIZE, SIZE]}
    imgs = body["images"]
    for k in ("t0", "t1_pred", "t1_truth", "t2", "abs_error"):
        assert imgs[k]["width"] == 128 and imgs[k]["height"] == 128
        assert _decode(imgs[k]).shape == (128, 128, 4)
    assert imgs["t0"]["vmin_k"] == 180 and imgs["t0"]["vmax_k"] == 330
    assert imgs["abs_error"]["vmin_k"] == 0 and imgs["abs_error"]["vmax_k"] == 15
    for which in ("model", "blend"):
        m = body["metrics"][which]
        assert set(m) >= {"l1_k", "rmse_k", "psnr", "ssim"}
        assert m["rmse_k"] >= m["l1_k"] > 0
    assert set(body["stats"]["t1_pred"]) == {"bt_min", "bt_max", "bt_mean", "nan_fraction"}
    assert body["backend"] and body["model_version"] and body["latency_ms"] >= 0
    assert len(telemetry.recent("insat3ds")) == 1


def test_interpolate_indexed_without_truth_and_space_is_nan(client: TestClient) -> None:
    body = client.post(
        "/v1/interpolate/indexed",
        json={
            "sensor": "insat3ds",
            "t0": _iso(BASE + timedelta(minutes=90)),
            "gap_min": 60,
            "size": 128,
            "center": [0, 0],
        },
    ).json()
    assert body["images"]["t1_truth"] is None and body["images"]["abs_error"] is None
    assert body["metrics"] == {"model": None, "blend": None}
    assert body["crop"]["row"] == 0 and body["crop"]["col"] == 0
    # The 180 K INSAT space corner is NaN, so transparent in the image and in the prediction.
    assert body["stats"]["t1_pred"]["nan_fraction"] > 0
    assert _decode(body["images"]["t0"])[0, 0, 3] == 0
    assert _decode(body["images"]["t0"])[64, 64, 3] == 255


def test_crop_clamp_and_size_validation(client: TestClient) -> None:
    url = "/v1/interpolate/indexed"
    base = {"sensor": "insat3ds", "t0": _iso(BASE), "gap_min": 60}
    body = client.post(url, json={**base, "size": 128, "center": [9999, -50]}).json()
    assert body["crop"] == {"row": 32, "col": 0, "size": 128, "frame_shape": [SIZE, SIZE]}
    for size in (64, 127, 1025):
        assert client.post(url, json={**base, "size": size}).status_code == 422
    assert client.post(url, json={**base, "center": [1, 2, 3], "size": 128}).status_code == 422
    assert corpus.crop_window((100, 300), 512, None) == (0, 100, 100)


def test_interpolate_indexed_errors(client: TestClient) -> None:
    url = "/v1/interpolate/indexed"
    ok = {"sensor": "insat3ds", "gap_min": 60, "size": 128}
    assert client.post(url, json={**ok, "sensor": "nope", "t0": _iso(BASE)}).status_code == 404
    # Indexed but not local.
    r = client.post(url, json={**ok, "t0": _iso(BASE + timedelta(minutes=210))})
    assert r.status_code == 404 and "No local insat3ds frame" in r.json()["detail"]
    # T2 falls in the missing granule.
    r = client.post(url, json={**ok, "t0": _iso(BASE + timedelta(minutes=90)), "gap_min": 30})
    assert r.status_code == 404 and "T2" in r.json()["detail"]
    assert client.post(url, json={**ok, "t0": _iso(BASE), "gap_min": 45}).status_code == 422
    assert client.post(url, json={**ok, "t0": "yesterday"}).status_code == 422
    assert client.post(url, json={**ok, "t0": _iso(BASE), "gap_min": 0}).status_code == 422


def test_timeline_interleaves_and_skips(client: TestClient) -> None:
    r = client.get("/v1/timeline/insat3ds?count=6&size=128")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["cadence_min"] == 30 and body["densified_cadence_min"] == 15
    kinds = [f["kind"] for f in body["frames"]]
    assert kinds == [
        "native",
        "interpolated",
        "native",
        "interpolated",
        "native",
        "interpolated",
        "native",
        "native",
        "interpolated",
        "native",
    ]
    assert body["frames"][2]["t"] == _iso(BASE + OFFSETS[1])
    assert body["frames"][3]["t"] == _iso(BASE + (OFFSETS[1] + OFFSETS[2]) / 2)
    assert body["skipped_pairs"] == [
        {
            "t0": _iso(BASE + timedelta(minutes=90)),
            "t2": _iso(BASE + timedelta(minutes=150)),
            "reason": "gap 60 min",
        }
    ]
    assert body["crop"]["size"] == 128
    assert all(f["image"]["width"] == 128 for f in body["frames"])
    assert len(telemetry.recent("insat3ds")) == 4


def test_timeline_start_center_and_errors(client: TestClient) -> None:
    body = client.get(
        "/v1/timeline/insat3ds",
        params={
            "start": _iso(BASE + timedelta(minutes=60)),
            "count": 2,
            "size": 128,
            "center": "0,159",
        },
    ).json()
    assert [f["kind"] for f in body["frames"]] == ["native", "interpolated", "native"]
    assert body["frames"][0]["t"] == _iso(BASE + timedelta(minutes=60))
    assert body["crop"]["row"] == 0 and body["crop"]["col"] == 32

    assert client.get("/v1/timeline/nope").status_code == 404
    assert client.get("/v1/timeline/goes19").status_code == 404
    r = client.get("/v1/timeline/insat3ds", params={"start": "2027-01-01T00:00:00Z"})
    assert r.status_code == 404
    assert client.get("/v1/timeline/insat3ds?size=64").status_code == 422
    assert client.get("/v1/timeline/insat3ds?count=1&size=128").status_code == 422
    assert client.get("/v1/timeline/insat3ds?center=abc&size=128").status_code == 422


def test_index_cache_follows_mtime(client: TestClient, data_root: Path) -> None:
    assert client.get("/v1/corpus/coverage").json()["sensors"][2]["frames"] == 7
    idx = data_root / "frames" / "insat3ds" / "index.csv"
    lines = idx.read_text().splitlines()
    idx.write_text("\n".join(lines[:-1]) + "\n")
    st = idx.stat()
    os.utime(idx, (st.st_atime, st.st_mtime + 5))
    by = {s["sensor"]: s for s in client.get("/v1/corpus/coverage").json()["sensors"]}
    assert by["insat3ds"]["frames"] == 6


def test_render_png_colormap_and_downscale() -> None:
    arr = np.linspace(180, 330, 64 * 64, dtype=np.float32).reshape(64, 64)
    arr[0, 0] = np.nan
    img = render_png(arr, max_side=32)
    assert (img["width"], img["height"]) == (32, 32)
    px = _decode(render_png(arr))
    assert px[0, 0, 3] == 0 and px[1, 1, 3] == 255
    # Cold renders bright, warm renders dark.
    assert px[0, 1, :3].astype(int).sum() > px[-1, -1, :3].astype(int).sum()
    err = render_png(np.zeros((8, 8)), 0, 15, cmap="error")
    assert err["vmax_k"] == 15


def test_quantize_bt_round_trips_within_a_step() -> None:
    import base64

    import numpy as np

    from antara.serving.render import THERMAL_VMAX_K, THERMAL_VMIN_K, quantize_bt

    bt = np.array([[200.0, np.nan], [255.5, 330.0]], dtype=np.float32)
    q = quantize_bt(bt)
    codes = np.frombuffer(base64.b64decode(q["u8_b64"]), dtype=np.uint8).reshape(2, 2)
    assert codes[0, 1] == 0
    back = THERMAL_VMIN_K + (codes.astype(float) - 1) / 254 * (THERMAL_VMAX_K - THERMAL_VMIN_K)
    step = (THERMAL_VMAX_K - THERMAL_VMIN_K) / 254
    assert abs(back[0, 0] - 200.0) <= step / 2 + 1e-6
    assert abs(back[1, 0] - 255.5) <= step / 2 + 1e-6
    assert codes[1, 1] == 255


def test_interpolate_indexed_provenance_and_run_history(client: TestClient) -> None:
    r = client.post(
        "/v1/interpolate/indexed",
        json={"sensor": "insat3ds", "t0": "2026-09-10T00:30:00Z", "gap_min": 60, "size": 128},
    )
    prov = r.json()["provenance"]
    assert [f["role"] for f in prov["frames"]] == ["T0", "T1 model", "T1", "T2"]
    t0 = prov["frames"][0]
    assert t0["file"].endswith(".h5") and t0["path"] and t0["timestamp"] == r.json()["t0"]
    assert t0["dataset"].endswith("antara-insat3ds-frames")
    assert prov["triplet"]["truth"] is True and len(prov["triplet"]["steps"]) == 5
    assert {c["check"] for c in prov["validation"]} >= {
        "Gap",
        "Cadence",
        "Same grid",
        "T0 BT range",
    }
    assert prov["geo"]["nominal"] is True and prov["geo"]["projection"]["sub_lon_deg"] == 82.0

    listed = client.get("/v1/runs").json()["items"]
    assert listed[0]["id"] == r.headers["X-Run-Id"]
    assert listed[0]["sensor"] == "insat3ds" and listed[0]["ssim"] is not None
    again = client.get(f"/v1/runs/{listed[0]['id']}").json()
    assert again["t0"] == r.json()["t0"]
    assert client.delete("/v1/runs").json()["deleted"] >= 1
    assert client.get("/v1/runs").json()["items"] == []


def test_latlon_centre_resolves_on_the_sensor_grid(client: TestClient) -> None:
    from antara.serving.routes_corpus import latlon_center

    r, c = latlon_center("insat3ds", "0,82")
    assert abs(r - (SIZE - 1) / 2) <= 1 and abs(c - (SIZE - 1) / 2) <= 1
    bad = client.get("/v1/timeline/insat3ds", params={"latlon": "0,-100"})
    assert bad.status_code == 422 and "not visible" in bad.json()["detail"]


def test_nowcast_returns_alerts_and_geojson(client: TestClient) -> None:
    r = client.get("/v1/nowcast/insat3ds", params={"count": 4, "size": 128})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) >= {"alerts", "counts", "geojson", "window", "latest", "thresholds"}
    assert body["geojson"]["type"] == "FeatureCollection"
    assert body["counts"]["warning"] + body["counts"]["watch"] == len(body["alerts"])
    assert body["latest"]["array"]["width"] > 0
    assert all(a["time"].endswith("Z") for a in body["alerts"])


def test_nowcast_regions_summarise_each_visible_region(client: TestClient) -> None:
    r = client.get("/v1/nowcast/insat3ds/regions", params={"count": 3})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["regions"] and all("label" in g for g in body["regions"])
    ok = [g for g in body["regions"] if "counts" in g]
    assert ok and all(len(g["top"]) <= 3 for g in ok)
    assert body["totals"]["warning"] == sum(g["counts"]["warning"] for g in ok)
