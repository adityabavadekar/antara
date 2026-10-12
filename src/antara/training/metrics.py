"""Evaluation metrics in Kelvin, reported per sensor and gap and as unweighted means."""

from __future__ import annotations

from collections import defaultdict

import numpy as np
import torch
import torch.nn as nn
from torch import Tensor

from antara.training.config import TrainConfig
from antara.training.losses import LossComputer, ssim

EVAL_BATCH = 32
# Share of a crop colder than the cloud threshold for it to count as convective.
CONVECTIVE_FRACTION = 0.1


def dice(pred: Tensor, gt: Tensor, threshold_norm: float) -> Tensor:
    """Per-sample Dice of the cold-cloud masks (x < threshold); 1.0 when both are clear sky."""
    p, g = (pred < threshold_norm).float(), (gt < threshold_norm).float()
    inter = (p * g).sum(dim=(1, 2, 3))
    denom = p.sum(dim=(1, 2, 3)) + g.sum(dim=(1, 2, 3))
    return torch.where(denom > 0, 2 * inter / denom.clamp_min(1), torch.ones_like(denom))


def score(pred: Tensor, gt: Tensor, blend: Tensor, cfg: TrainConfig) -> dict[str, float]:
    """Metrics for one set of crops; `residual_k` shows how far the model moves off the blend."""
    pred, gt, blend = pred.float(), gt.float(), blend.float()
    scale = cfg.norm_range_k
    err = (pred - gt) * scale
    rmse = torch.sqrt((err**2).mean(dim=(1, 2, 3)))
    threshold = (cfg.cloud_threshold_k - cfg.norm_min_k) / scale
    s = ssim(pred, gt)
    out = {
        "l1_k": float(err.abs().mean()),
        "rmse_k": float(rmse.mean()),
        "psnr": float((20 * torch.log10(scale / rmse.clamp_min(1e-6))).mean()),
        "ssim": float(s.mean()),
        f"dice_{int(cfg.cloud_threshold_k)}k": float(dice(pred, gt, threshold).mean()),
        "residual_k": float(((pred - blend) * scale).abs().mean()),
    }
    # Clear-sky crops are easy for any method; score the convective ones separately.
    active = (gt < threshold).float().mean(dim=(1, 2, 3)) >= CONVECTIVE_FRACTION
    if active.any():
        out["l1_k_convective"] = float(err[active].abs().mean())
        out["ssim_convective"] = float(s[active].mean())
    return out


@torch.no_grad()
def evaluate(
    model: nn.Module | None,
    sets: dict[tuple[str, int], Tensor],
    device: torch.device,
    cfg: TrainConfig,
    losses: LossComputer,
) -> dict[str, float]:
    """Metrics per sensor and gap, their means and loss terms; `model=None` scores the blend."""
    was_training = model.training if model is not None else False
    if model is not None:
        model.eval()
    metrics: dict[str, float] = {}
    per_metric: dict[str, list[float]] = defaultdict(list)
    per_term: dict[str, list[float]] = defaultdict(list)
    try:
        for (sensor, gap), crops in sets.items():
            preds, gts, blends = [], [], []
            for i in range(0, len(crops), EVAL_BATCH):
                c = crops[i : i + EVAL_BATCH].to(device)
                x0, gt, x2 = c[:, 0:1], c[:, 1:2], c[:, 2:3]
                blend = 0.5 * x0 + 0.5 * x2
                pred = blend if model is None else model(x0, x2, 0.5, float(gap))
                preds.append(pred.float())
                gts.append(gt.float())
                blends.append(blend.float())
            pred, gt, blend = torch.cat(preds), torch.cat(gts), torch.cat(blends)
            for name, value in score(pred, gt, blend, cfg).items():
                metrics[f"{name}_{sensor}_gap{gap}"] = value
                per_metric[name].append(value)
            for name, value in losses(pred, gt).items():
                per_term[name].append(float(value))
    finally:
        if model is not None:
            model.train(was_training)
    metrics.update({f"{name}_mean": float(np.mean(v)) for name, v in per_metric.items()})
    metrics.update({f"loss_{name}": float(np.mean(v)) for name, v in per_term.items()})
    return metrics
