"""Training losses on [0, 1]-normalized brightness temperature.

Everything is computed in float32 because autocast hands back fp16 predictions, and SSIM's
variance terms lose too much precision in half.
"""

from __future__ import annotations

import torch
import torch.nn.functional as F  # noqa: N812
from torch import Tensor

_WIN = 7
_C1 = 0.01**2
_C2 = 0.03**2


def ssim_map(pred: Tensor, gt: Tensor) -> Tensor:
    """Per-pixel SSIM, equivalent to skimage's `structural_similarity` defaults at data_range=1.

    7x7 uniform window with sample-covariance correction; the map covers only valid positions,
    which is what skimage averages over after cropping its border.
    """
    pred, gt = pred.float(), gt.float()
    n = _WIN * _WIN
    k = torch.full((1, 1, _WIN, _WIN), 1.0 / n, device=pred.device, dtype=torch.float32)
    mx, my = F.conv2d(pred, k), F.conv2d(gt, k)
    cov = n / (n - 1)
    vx = cov * (F.conv2d(pred * pred, k) - mx * mx)
    vy = cov * (F.conv2d(gt * gt, k) - my * my)
    vxy = cov * (F.conv2d(pred * gt, k) - mx * my)
    return ((2 * mx * my + _C1) * (2 * vxy + _C2)) / ((mx**2 + my**2 + _C1) * (vx + vy + _C2))


def ssim(pred: Tensor, gt: Tensor) -> Tensor:
    """Mean SSIM per sample, shape [N]."""
    return ssim_map(pred, gt).mean(dim=(1, 2, 3))


def gradient_loss(pred: Tensor, gt: Tensor) -> Tensor:
    """L1 between finite differences, so blurred cloud edges cost more than L1 alone charges."""
    pred, gt = pred.float(), gt.float()

    def grads(x: Tensor) -> tuple[Tensor, Tensor]:
        return x[..., :, 1:] - x[..., :, :-1], x[..., 1:, :] - x[..., :-1, :]

    (px, py), (gx, gy) = grads(pred), grads(gt)
    return (px - gx).abs().mean() + (py - gy).abs().mean()


class LossComputer:
    """Weighted sum of the loss terms. Every term is computed even at weight 0 so it can be logged."""

    TERMS = ("l1", "ssim", "gradient")

    def __init__(self, weights: dict[str, float]) -> None:
        unknown = set(weights) - set(self.TERMS)
        if unknown:
            raise ValueError(f"unknown loss terms {sorted(unknown)}; expected {self.TERMS}")
        self.weights = {name: float(weights.get(name, 0.0)) for name in self.TERMS}

    def __call__(self, pred: Tensor, gt: Tensor) -> dict[str, Tensor]:
        pred, gt = pred.float(), gt.float()
        terms = {
            "l1": F.l1_loss(pred, gt),
            "ssim": 1 - ssim(pred, gt).mean(),
            "gradient": gradient_loss(pred, gt),
        }
        total = torch.zeros((), device=pred.device)
        for name, value in terms.items():
            total = total + self.weights[name] * value
        terms["total"] = total
        return terms

    def weighted(self, terms: dict[str, Tensor]) -> dict[str, float]:
        """Each term's contribution to the total, for logging how the loss is balanced."""
        return {f"{name}_weighted": self.weights[name] * float(terms[name]) for name in self.TERMS}
