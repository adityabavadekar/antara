"""Small trainable interpolator used by the local smoke-training command."""

from __future__ import annotations

import torch
import torch.nn as nn


class TinyInterpolator(nn.Module):
    """Compact interpolation model with the serving pipeline's tensor contract."""

    def __init__(self) -> None:
        super().__init__()
        self.network = nn.Sequential(
            nn.Conv2d(3, 16, kernel_size=3, padding=1),
            nn.ReLU(),
            nn.Conv2d(16, 16, kernel_size=3, padding=1),
            nn.ReLU(),
            nn.Conv2d(16, 1, kernel_size=3, padding=1),
            nn.Sigmoid(),
        )

    def forward(self, x0: torch.Tensor, x2: torch.Tensor, time_step: float = 0.5) -> torch.Tensor:
        time_map = torch.full_like(x0, time_step)
        linear_blend = (1.0 - time_step) * x0 + time_step * x2
        residual = self.network(torch.cat((x0, x2, time_map), dim=1)) - 0.5
        return torch.clamp(linear_blend + 0.1 * residual, 0.0, 1.0)


def train_smoke_checkpoint(output_path: str, steps: int = 8) -> float:
    """Train on deterministic synthetic pairs and save a serving-compatible TorchScript model."""
    torch.manual_seed(42)
    model = TinyInterpolator()
    optimizer = torch.optim.Adam(model.parameters(), lr=2e-3)
    loss_fn = nn.MSELoss()

    model.train()
    final_loss = 0.0
    for _ in range(steps):
        x0 = torch.rand(4, 1, 32, 32)
        x2 = torch.rand(4, 1, 32, 32)
        time_step = 0.5
        target = (1.0 - time_step) * x0 + time_step * x2
        prediction = model(x0, x2, time_step)
        loss = loss_fn(prediction, target)
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
        final_loss = float(loss.detach())

    model.eval()
    scripted = torch.jit.script(model)
    scripted.save(output_path)
    return final_loss
