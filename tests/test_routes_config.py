from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from antara.config import BT_PHYSICAL_MAX_K, BT_PHYSICAL_MIN_K, get_params, get_settings
from antara.data.ingest import store
from antara.serving import cache, corpus, render, routes_config, scoring
from antara.serving.routes_config import router
from antara.serving.routes_corpus import MAX_CROP, MIN_CROP
from antara.serving.routes_upload import DEFAULT_UPLOAD_GAP_MIN
from antara.serving.uploads import FORMATS, MAX_UPLOAD_BYTES


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # Two insat3ds rows, one copied locally; no other sensor has an index.
    d = tmp_path / "frames" / "insat3ds"
    d.mkdir(parents=True)
    store(np.full((8, 8), 250.0, dtype=np.float32), d / "a.h5")
    with (d / "index.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["sensor", "timestamp", "path"])
        w.writeheader()
        w.writerow({"sensor": "insat3ds", "timestamp": "2026-09-10T00:00:00+00:00", "path": "a.h5"})
        w.writerow({"sensor": "insat3ds", "timestamp": "2026-09-10T00:30:00+00:00", "path": "b.h5"})
    monkeypatch.setenv("ANTARA_DATA_ROOT", str(tmp_path))
    monkeypatch.delenv("ANTARA_REDIS_URL", raising=False)
    for c in (get_settings.cache_clear, get_params.cache_clear, corpus.clear_caches):
        c()
    routes_config.clear_cache()
    cache.reset()
    app = FastAPI()
    app.include_router(router)
    yield TestClient(app)
    for c in (get_settings.cache_clear, get_params.cache_clear, corpus.clear_caches):
        c()
    routes_config.clear_cache()
    cache.reset()


def test_shape_and_values_follow_params(client: TestClient) -> None:
    r = client.get("/v1/config")
    assert r.status_code == 200
    body = r.json()
    params = get_params()
    data, display = params["data"], params["display"]

    assert [s["id"] for s in body["sensors"]] == data["sensors"]
    for s in body["sensors"]:
        assert s["label"] == data["sensor_labels"][s["id"]]
        assert s["band"] == data["bands"][s["id"]]
        assert s["cadence_min"] == data["cadence_min"][s["id"]]
    assert body["bt_display_k"] == display["bt_display_k"]
    assert body["error_display_k"] == display["error_display_k"]
    assert body["bt_valid_k"] == [BT_PHYSICAL_MIN_K, BT_PHYSICAL_MAX_K]
    assert body["legend_ticks_k"] == display["legend_ticks_k"]
    assert body["cloud_threshold_k"] == params["evaluate"]["cloud_dice_thresholds_k"][0]
    assert [c["label"] for c in body["bt_classes"]] == [c["label"] for c in display["bt_classes"]]
    assert body["bt_classes"][-1]["below_k"] is None  # the catch-all class
    assert body["crop"] == {
        "sizes": display["crop_sizes"],
        "default": display["crop_default"],
        "timeline_default": body["crop"]["timeline_default"],
        "timeline_max_frames": 24,
        "min": MIN_CROP,
        "max": MAX_CROP,
    }
    assert body["crop"]["default"] in body["crop"]["sizes"]
    assert body["crop"]["timeline_default"] in body["crop"]["sizes"]
    assert body["upload"] == {
        "max_bytes": MAX_UPLOAD_BYTES,
        "formats": list(FORMATS),
        "default_gap_min": DEFAULT_UPLOAD_GAP_MIN,
    }


def test_display_ranges_match_the_renderer(client: TestClient) -> None:
    body = client.get("/v1/config").json()
    # The UI legends and canvas assume the server PNGs use these ranges and ramps.
    assert body["bt_display_k"] == [render.THERMAL_VMIN_K, render.THERMAL_VMAX_K]
    assert body["error_display_k"] == [render.ERROR_VMIN_K, render.ERROR_VMAX_K]
    for name, points in (("thermal", render.THERMAL_POINTS), ("error", render.ERROR_POINTS)):
        assert body["colormaps"][name]["stops"] == [[p, list(rgb)] for p, rgb in points]


def test_metric_catalog_matches_scored_keys(client: TestClient) -> None:
    body = client.get("/v1/config").json()
    truth = np.linspace(200.0, 300.0, 64 * 64, dtype=np.float32).reshape(64, 64)
    scored = scoring.score(truth + 1.0, truth)
    assert scored is not None
    keys = [m["key"] for m in body["metrics"]]
    assert set(keys) <= set(scored)
    assert f"dice_{int(body['cloud_threshold_k'])}k" in keys
    dice = next(m for m in body["metrics"] if m["key"].startswith("dice_"))
    assert dice["label"] == "Dice (cloud < 240 K)"
    assert body["cloud_threshold_k"] == scoring.CLOUD_THRESHOLD_K
    for m in body["metrics"]:
        assert set(m) == {"key", "label", "unit", "digits", "higher_is_better"}


def test_gaps_and_local_frames_per_sensor(client: TestClient) -> None:
    body = client.get("/v1/config").json()
    by_id = {s["id"]: s for s in body["sensors"]}
    strides = get_params()["triplets"]["gap_strides_min"]
    for s in body["sensors"]:
        want = [g for g in strides if (g / 2) % s["cadence_min"] == 0]
        assert s["gaps_min"] == want
    # 10-min cadence: every stride has a midpoint slot; 30-min: only 60 does.
    assert by_id["goes19"]["gaps_min"] == [20, 40, 60]
    assert by_id["insat3ds"]["gaps_min"] == [60]
    assert by_id["insat3ds"]["local_frames"] == 1
    assert by_id["goes19"]["local_frames"] == 0


def test_etag_and_304(client: TestClient) -> None:
    r = client.get("/v1/config")
    assert r.headers["cache-control"] == "public, max-age=300"
    etag = r.headers["etag"]
    again = client.get("/v1/config", headers={"If-None-Match": etag})
    assert again.status_code == 304
    assert again.content == b""
    assert client.get("/v1/config", headers={"If-None-Match": '"stale"'}).status_code == 200


def test_config_sensor_geography(client) -> None:
    insat = next(s for s in client.get("/v1/config").json()["sensors"] if s["id"] == "insat3ds")
    assert insat["sub_lon_deg"] == 82.0
    assert insat["default_region"]["label"] == "Central India"
    assert insat["dataset_url"].endswith("antara-insat3ds-frames")
