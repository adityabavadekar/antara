from datetime import UTC, datetime, timedelta

import numpy as np

from antara.evaluation import cross_sensor as xs
from antara.serving import geo

T = datetime(2026, 9, 3, tzinfo=UTC)
INSAT = {"sub_lon_deg": 82.0, "step_urad": 111.77, "native_px": 2816}


def test_triples_need_a_truth_scan_at_the_midpoint() -> None:
    s = [T + timedelta(minutes=30 * i) for i in range(20)]
    r = [T + timedelta(minutes=30 * i + 15) for i in range(20) if i != 3]
    found = xs.triples(s, r, 30, (0.7, 0.1, 0.2))
    assert len(found) == 18  # 19 pairs, one without a 3DR scan
    assert all(t.t1 - t.t0 == timedelta(minutes=15) for t in found)
    assert {t.split for t in found} == {"train", "val", "test"}
    assert found[0].split == "train" and found[-1].split == "test"


def test_reproject_onto_the_same_grid_is_identity() -> None:
    p = geo.projection(INSAT, (2816, 2805))
    rng = np.random.default_rng(0)
    frame = np.full((2816, 2805), np.nan, np.float32)
    frame[700:900, 1200:1400] = rng.uniform(200, 300, (200, 200))
    out = xs.reproject(frame, p, p, 750, 1250, 64)
    assert np.allclose(out, frame[750:814, 1250:1314], atol=1e-3)


def test_reproject_across_longitudes_keeps_the_ground_point() -> None:
    ps = geo.projection(INSAT, (2816, 2805))
    pr = geo.projection({**INSAT, "sub_lon_deg": 74.0}, (2816, 2805))
    lat, lon = geo.latlon_grid(ps, np.array([[820]]), np.array([[1330]]))
    r, c = geo.pixel_grid(pr, lat, lon)
    rr, cc = round(float(r[0, 0])), round(float(c[0, 0]))
    frame = np.zeros((2816, 2805), np.float32)
    frame[rr - 2 : rr + 3, cc - 2 : cc + 3] = 250.0
    out = xs.reproject(frame, pr, ps, 818, 1328, 5)
    assert out[2, 2] == np.float32(250.0)


def test_scores_and_summary() -> None:
    truth = np.full((32, 32), 250.0, np.float32)
    s = xs.scores(truth + 2.0, truth, 150.0)
    assert s["mae_k"] == 2.0 and s["bias_k"] == 2.0
    assert xs.scores(np.full((32, 32), np.nan), truth, 150.0) == {}
    summary = xs.summarize([{"model": s, "blend": s, "persistence": s}])
    assert summary["model_mae_k"] == 2.0 and summary["pairs"] == 1.0
