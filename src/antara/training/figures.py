"""Diagnostic figures logged as run artifacts.

matplotlib is an optional extra, so it is imported inside each function; callers close the figures.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import torch
import torch.nn as nn
from torch import Tensor

from antara.training.config import TrainConfig

if TYPE_CHECKING:
    from matplotlib.figure import Figure


def _pyplot():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    return plt


@torch.no_grad()
def triplet_figure(
    model: nn.Module,
    sets: dict[tuple[str, int], Tensor],
    device: torch.device,
    cfg: TrainConfig,
    title: str,
) -> Figure:
    """The middle crop of each sensor x gap, with blend and model errors side by side."""
    plt = _pyplot()
    was_training = model.training
    model.eval()
    keys = sorted(sets)
    fig, axes = plt.subplots(len(keys), 5, figsize=(17, 3.4 * len(keys)), squeeze=False)
    scale = cfg.norm_range_k
    titles = ["T0", "T1 truth", "T1 model", "|blend - truth| K", "|model - truth| K"]
    try:
        for row, key in enumerate(keys):
            mid = len(sets[key]) // 2
            c = sets[key][mid : mid + 1].to(device)
            x0, gt, x2 = c[:, 0:1], c[:, 1:2], c[:, 2:3]
            pred = model(x0, x2, 0.5, float(key[1])).float()
            blend = 0.5 * x0 + 0.5 * x2
            panels = [x0, gt, pred, (blend - gt).abs(), (pred - gt).abs()]
            for col, (img, name) in enumerate(zip(panels, titles, strict=True)):
                a = img.squeeze().float().cpu().numpy()
                ax = axes[row][col]
                if col < 3:
                    ax.imshow(a * scale + cfg.norm_min_k, cmap="inferno_r", vmin=190, vmax=310)
                else:
                    ax.imshow(a * scale, cmap="magma", vmin=0, vmax=15)
                ax.set_title(f"{key[0]} {key[1]}m: {name}" if col == 0 else name, fontsize=9)
                ax.axis("off")
    finally:
        model.train(was_training)
    fig.suptitle(title)
    fig.tight_layout()
    return fig


def gap_figure(model_metrics: dict[str, float], baseline_metrics: dict[str, float]) -> Figure:
    """L1 and SSIM per sensor x gap, blend against model, to show where the model earns its keep."""
    plt = _pyplot()
    prefix = "l1_k_"
    keys = sorted(
        k[len(prefix) :] for k in model_metrics if k.startswith(prefix) and not k.endswith("_mean")
    )
    fig, axes = plt.subplots(1, 2, figsize=(12, 4))
    xs = np.arange(len(keys))
    panels = ((axes[0], "l1_k", "Test L1 (K), lower is better"), (axes[1], "ssim", "Test SSIM"))
    for ax, metric, label in panels:
        ax.bar(
            xs - 0.2, [baseline_metrics[f"{metric}_{k}"] for k in keys], 0.4, label="linear blend"
        )
        ax.bar(xs + 0.2, [model_metrics[f"{metric}_{k}"] for k in keys], 0.4, label="model")
        ax.set_xticks(xs, keys, rotation=30, ha="right")
        ax.set_title(label)
        ax.legend()
    fig.tight_layout()
    return fig


def history_figure(history: list[dict[str, float]]) -> Figure:
    """Loss curves and validation metrics per epoch against the constant blend baseline."""
    plt = _pyplot()

    def col(name: str) -> list[float]:
        return [row[name] for row in history]

    epochs = col("epoch")
    fig, axes = plt.subplots(1, 3, figsize=(16, 4))
    axes[0].plot(epochs, col("train/loss_total"), label="train")
    axes[0].plot(epochs, col("val/loss_total"), label="val")
    axes[0].set_title("Total loss")
    axes[1].plot(epochs, col("val/ssim_mean"), label="model")
    axes[1].axhline(history[0]["baseline/ssim_mean"], ls="--", c="gray", label="linear blend")
    axes[1].set_title("Val SSIM (mean over sensor x gap)")
    axes[2].plot(epochs, col("val/l1_k_mean"), label="model")
    axes[2].axhline(history[0]["baseline/l1_k_mean"], ls="--", c="gray", label="linear blend")
    axes[2].set_title("Val L1 (K)")
    for ax in axes:
        ax.set_xlabel("epoch")
        ax.legend()
    fig.tight_layout()
    return fig
