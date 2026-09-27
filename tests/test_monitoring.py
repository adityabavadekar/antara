"""Drift statistics and the retrain rule, on synthetic arrays."""

from __future__ import annotations

import numpy as np
import pytest

from antara.monitoring import (
    Z_THRESHOLD,
    DriftResult,
    bt_histogram,
    ks_drift,
    prediction_drift,
    psi_drift,
    psi_from_histograms,
    retrain_decision,
)


def _bt(mean: float, std: float, n: int, seed: int) -> np.ndarray:
    return np.random.default_rng(seed).normal(mean, std, n).astype(np.float32)


def test_histogram_is_normalised_and_ignores_nan() -> None:
    bt = np.array([200.0, 200.0, 250.0, np.nan, np.inf, 300.0])
    h = bt_histogram(bt, bins=10, vmin=180.0, vmax=330.0)
    assert h.shape == (10,)
    assert h.sum() == pytest.approx(1.0)
    # 4 finite values; the two at 200 K share a bin.
    assert h.max() == pytest.approx(0.5)


def test_histogram_clips_out_of_range_into_edge_bins() -> None:
    h = bt_histogram(np.array([100.0, 400.0]), bins=4, vmin=180.0, vmax=330.0)
    assert h[0] == pytest.approx(0.5)
    assert h[-1] == pytest.approx(0.5)


def test_histogram_all_nan_is_zero() -> None:
    h = bt_histogram(np.full(5, np.nan), bins=8, vmin=180.0, vmax=330.0)
    assert h.shape == (8,)
    assert not h.any()


def test_ks_identical_distribution_not_drifted_and_subsampled() -> None:
    ref = _bt(270.0, 20.0, 200_000, 0)
    cur = _bt(270.0, 20.0, 150_000, 1)
    res = ks_drift(ref, cur, p_threshold=0.01, sample_size=5000)
    assert res.n_reference == 5000
    assert res.n_current == 5000
    assert not res.drifted
    assert res.p_value is not None
    assert res.p_value > 0.01


def test_ks_shifted_distribution_drifted() -> None:
    ref = _bt(270.0, 20.0, 50_000, 0)
    cur = _bt(262.0, 20.0, 50_000, 1)
    res = ks_drift(ref, cur, p_threshold=0.01)
    assert res.drifted
    assert res.p_value is not None
    assert res.p_value < 0.01


def test_ks_ignores_nan() -> None:
    ref = _bt(270.0, 20.0, 1000, 0)
    cur = np.concatenate([_bt(270.0, 20.0, 1000, 1), np.full(500, np.nan, np.float32)])
    res = ks_drift(ref, cur, p_threshold=0.01)
    assert res.n_current == 1000


def test_psi_same_distribution_near_zero() -> None:
    res = psi_drift(_bt(270.0, 20.0, 100_000, 0), _bt(270.0, 20.0, 100_000, 1), 64, 0.2)
    assert res.name == "psi_bt"
    assert res.statistic < 0.01
    assert not res.drifted


def test_psi_shifted_distribution_exceeds_threshold() -> None:
    res = psi_drift(_bt(270.0, 20.0, 100_000, 0), _bt(240.0, 25.0, 100_000, 1), 64, 0.2)
    assert res.statistic > 0.2
    assert res.drifted


def test_psi_from_empty_histogram_is_not_drift() -> None:
    res = psi_from_histograms(np.zeros(8), np.full(8, 1 / 8), 0.2)
    assert not res.drifted
    assert np.isnan(res.statistic)


def test_prediction_drift_z_scores() -> None:
    ref = {"bt_mean": (270.0, 2.0), "cloud_fraction": (0.3, 0.05)}
    ok = prediction_drift({"bt_mean": 271.0, "cloud_fraction": 0.32}, ref)
    assert [r.name for r in ok] == ["bt_mean_z", "cloud_fraction_z"]
    assert ok[0].statistic == pytest.approx(0.5)
    assert not any(r.drifted for r in ok)
    assert all(r.threshold == Z_THRESHOLD for r in ok)

    bad = prediction_drift({"bt_mean": 250.0, "cloud_fraction": 0.3}, ref)
    assert bad[0].drifted
    assert bad[0].statistic == pytest.approx(10.0)
    assert not bad[1].drifted


def test_prediction_drift_floors_tiny_std_and_skips_missing() -> None:
    res = prediction_drift(
        {"bt_mean": 270.4}, {"bt_mean": (270.0, 0.0), "cloud_fraction": (0.3, 0.1)}
    )
    assert len(res) == 1
    # std 0 is floored (0.5 K), so 0.4 K is not drift.
    assert not res[0].drifted
    assert prediction_drift({"bt_mean": float("nan")}, {"bt_mean": (270.0, 1.0)}) == []


def _drift(drifted: bool) -> list[DriftResult]:
    return [DriftResult("insat3ds/bt_mean_z", 5.0 if drifted else 0.1, 3.0, drifted)]


@pytest.mark.parametrize(
    ("drifted", "shadow", "new_frames", "expected"),
    [
        (False, None, 0, False),
        (False, None, 5000, False),  # data without a trigger: nothing to fix
        (True, None, 10, False),  # trigger without data: retraining reproduces the model
        (True, None, 2000, True),
        (False, 0.70, 2500, True),  # shadow SSIM below floor
        (False, 0.70, 100, False),
        (False, 0.90, 5000, False),  # shadow SSIM healthy
        (True, 0.70, 3000, True),
    ],
)
def test_retrain_decision_truth_table(
    drifted: bool, shadow: float | None, new_frames: int, expected: bool
) -> None:
    trigger, reason = retrain_decision(_drift(drifted), shadow, 0.8, 2000, new_frames)
    assert trigger is expected
    assert f"{new_frames} new frames" in reason
    if drifted:
        assert "insat3ds/bt_mean_z" in reason
    if not drifted and (shadow is None or shadow >= 0.8):
        assert reason.startswith("no drift")


def test_retrain_decision_reason_matches_contract_example() -> None:
    assert retrain_decision([], None, 0.8, 2000, 0) == (
        False,
        "no drift; 0 new frames since last training run",
    )
