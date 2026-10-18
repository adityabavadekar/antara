from __future__ import annotations

import numpy as np
import pytest
import torch
from skimage.metrics import structural_similarity

from antara.training.config import TrainConfig
from antara.training.losses import LossComputer, gradient_loss, ssim
from antara.training.metrics import dice, evaluate, score
from antara.training.model import GapUNet

CFG = TrainConfig(run_name="test", sensors=("goes19", "insat3ds"), gaps=(20, 60), cadence_min={})
WEIGHTS = {"l1": 1.0, "ssim": 0.2, "gradient": 0.1}


def _sets(n: int = 4, size: int = 32) -> dict[tuple[str, int], torch.Tensor]:
    gen = torch.Generator().manual_seed(0)
    return {
        ("goes19", 20): torch.rand(n, 3, size, size, generator=gen),
        ("insat3ds", 60): torch.rand(n, 3, size, size, generator=gen),
    }


@pytest.mark.parametrize("case", ["random", "correlated", "identical", "constant_offset"])
def test_ssim_matches_skimage(case: str) -> None:
    rng = np.random.default_rng(1)
    a = rng.random((64, 64))
    b = {
        "random": rng.random((64, 64)),
        "correlated": np.clip(a + 0.1 * rng.standard_normal((64, 64)), 0, 1),
        "identical": a.copy(),
        "constant_offset": np.clip(a * 0.8 + 0.1, 0, 1),
    }[case]
    expected = structural_similarity(a, b, data_range=1.0)
    got = ssim(torch.from_numpy(a)[None, None].float(), torch.from_numpy(b)[None, None].float())
    assert got.shape == (1,)
    assert float(got[0]) == pytest.approx(expected, abs=1e-5)
    if case == "identical":
        assert float(got[0]) == pytest.approx(1.0, abs=1e-6)


def test_loss_computer_rejects_unknown_term() -> None:
    with pytest.raises(ValueError, match="perceptual"):
        LossComputer({"l1": 1.0, "perceptual": 0.5})


def test_loss_total_is_weighted_sum_and_zero_weight_reported() -> None:
    losses = LossComputer({"l1": 1.0, "ssim": 0.2})
    pred, gt = torch.rand(2, 1, 32, 32), torch.rand(2, 1, 32, 32)
    terms = losses(pred, gt)
    assert set(terms) == {"l1", "ssim", "gradient", "total"}
    assert float(terms["gradient"]) == pytest.approx(float(gradient_loss(pred, gt)))
    assert float(terms["gradient"]) > 0
    expected = float(terms["l1"]) + 0.2 * float(terms["ssim"])
    assert float(terms["total"]) == pytest.approx(expected, rel=1e-6)
    weighted = losses.weighted(terms)
    assert weighted["gradient_weighted"] == 0.0
    assert sum(weighted.values()) == pytest.approx(float(terms["total"]), rel=1e-6)


def test_loss_accepts_fp16() -> None:
    pred, gt = torch.rand(2, 1, 32, 32).half(), torch.rand(2, 1, 32, 32)
    terms = LossComputer(WEIGHTS)(pred, gt)
    assert terms["total"].dtype == torch.float32
    assert torch.isfinite(terms["total"])


def test_dice_known_masks() -> None:
    pred = torch.ones(2, 1, 4, 4)
    gt = torch.ones(2, 1, 4, 4)
    pred[0, 0, :2] = 0.0  # 8 cold pixels
    gt[0, 0, :1] = 0.0  # 4 cold pixels, all inside pred's mask
    d = dice(pred, gt, 0.5)
    assert float(d[0]) == pytest.approx(2 * 4 / (8 + 4))
    assert float(d[1]) == 1.0


def test_score_perfect_prediction() -> None:
    gt = torch.rand(3, 1, 32, 32)
    blend = gt + 0.1
    m = score(gt, gt, blend, CFG)
    assert {"l1_k", "rmse_k", "psnr", "ssim", "dice_240k", "residual_k"} <= set(m)
    assert m["l1_k"] == 0.0
    assert m["rmse_k"] == 0.0
    assert m["ssim"] == pytest.approx(1.0, abs=1e-6)
    assert m["dice_240k"] == 1.0
    assert m["residual_k"] == pytest.approx(0.1 * CFG.norm_range_k, rel=1e-4)


def test_score_convective_subset() -> None:
    gt = torch.full((2, 1, 32, 32), 0.9)
    gt[0, :, :16] = 0.1  # half the first crop colder than 240 K
    pred = gt + 0.01
    m = score(pred, gt, gt, CFG)
    assert m["l1_k_convective"] == pytest.approx(0.01 * CFG.norm_range_k, rel=1e-3)
    assert "ssim_convective" in m
    assert "l1_k_convective" not in score(gt[1:], gt[1:], gt[1:], CFG)


def test_evaluate_baseline_keys() -> None:
    m = evaluate(None, _sets(), torch.device("cpu"), CFG, LossComputer(WEIGHTS))
    for metric in ("l1_k", "rmse_k", "psnr", "ssim", "dice_240k", "residual_k"):
        assert f"{metric}_goes19_gap20" in m
        assert f"{metric}_insat3ds_gap60" in m
        assert m[f"{metric}_mean"] == pytest.approx(
            (m[f"{metric}_goes19_gap20"] + m[f"{metric}_insat3ds_gap60"]) / 2
        )
    assert {f"loss_{t}" for t in ("l1", "ssim", "gradient", "total")} <= set(m)
    assert m["residual_k_mean"] == 0.0


def test_evaluate_model_restores_training_mode() -> None:
    torch.manual_seed(0)
    model = GapUNet(width=8)
    model.train()
    m = evaluate(model, _sets(n=3), torch.device("cpu"), CFG, LossComputer(WEIGHTS))
    assert model.training
    assert np.isfinite(m["loss_total"])
    model.eval()
    evaluate(model, _sets(n=3), torch.device("cpu"), CFG, LossComputer(WEIGHTS))
    assert not model.training


def test_figures_render() -> None:
    pytest.importorskip("matplotlib")
    import matplotlib.pyplot as plt
    from matplotlib.figure import Figure

    from antara.training.figures import gap_figure, history_figure, triplet_figure

    sets = _sets(n=2)
    model = GapUNet(width=8)
    losses = LossComputer(WEIGHTS)
    cpu = torch.device("cpu")
    history = [
        {
            "epoch": float(e),
            "train/loss_total": 0.5 / e,
            "val/loss_total": 0.6 / e,
            "val/ssim_mean": 0.8 + 0.01 * e,
            "val/l1_k_mean": 3.0 / e,
            "baseline/ssim_mean": 0.8,
            "baseline/l1_k_mean": 3.0,
        }
        for e in (1, 2, 3)
    ]
    figs = [
        triplet_figure(model, sets, cpu, CFG, "test"),
        gap_figure(evaluate(model, sets, cpu, CFG, losses), evaluate(None, sets, cpu, CFG, losses)),
        history_figure(history),
    ]
    for fig in figs:
        assert isinstance(fig, Figure)
        plt.close(fig)
