from datetime import UTC, datetime, timedelta

import numpy as np

from antara import nowcast

T = datetime(2026, 9, 10, tzinfo=UTC)
CROP = {"row": 0, "col": 0, "size": 64, "frame_shape": [64, 64]}


def _frames(cool: bool, move: bool) -> list:
    a = np.full((64, 64), 280.0, np.float32)
    a[20:30, 20:30] = 235.0
    b = a.copy()
    if move:
        b = np.roll(a, 3, axis=1)
    if cool:
        b[22:28, 22:28] -= 20.0
    return [(T, "native", a), (T + timedelta(minutes=15), "interpolated", b)]


def test_a_cooling_cell_is_flagged() -> None:
    out = nowcast.detect(
        _frames(cool=True, move=False), nowcast.Thresholds(), "insat3ds", None, CROP
    )
    assert len(out) == 1
    a = out[0]
    assert a["severity"] == "warning" and a["min_bt_k"] == 215.0
    assert a["cooling_k_per_15min"] <= -19.9 and a["uses_model_frame"] is True
    assert a["area_km2"] == 36 * 16


def test_a_cloud_that_only_moves_is_not_flagged() -> None:
    assert (
        nowcast.detect(_frames(cool=False, move=True), nowcast.Thresholds(), "insat3ds", None, CROP)
        == []
    )


def test_warm_cooling_is_ignored_and_geojson_needs_coordinates() -> None:
    a = np.full((64, 64), 290.0, np.float32)
    b = a - 20.0  # cooling, but far warmer than any convective top
    frames = [(T, "native", a), (T + timedelta(minutes=15), "native", b)]
    assert nowcast.detect(frames, nowcast.Thresholds(), "insat3ds", None, CROP) == []
    alert = {"latlon": None, "severity": "watch"}
    assert nowcast.to_geojson([alert], "insat3ds")["features"] == []
