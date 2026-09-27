"""Gap-conditioned U-Net: a bounded residual over the linear blend of T0 and T2."""

from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F  # noqa: N812


def _block(cin: int, cout: int) -> nn.Sequential:
    return nn.Sequential(
        nn.Conv2d(cin, cout, 3, padding=1),
        nn.GroupNorm(8, cout),
        nn.SiLU(),
        nn.Conv2d(cout, cout, 3, padding=1),
        nn.GroupNorm(8, cout),
        nn.SiLU(),
    )


class GapUNet(nn.Module):
    """Matches the serving contract: `forward(x0, x2, time_step)` on [0, 1]-normalized BT.

    `gap_min` defaults to 60 so the API, which does not pass it yet, gets INSAT's gap.
    Inputs of any size are padded to a multiple of 8 and cropped back.
    """

    def __init__(self, width: int = 32, residual_scale: float = 0.25) -> None:
        super().__init__()
        w = width
        self.residual_scale = residual_scale
        self.e1 = _block(4, w)
        self.e2 = _block(w, w * 2)
        self.e3 = _block(w * 2, w * 4)
        self.mid = _block(w * 4, w * 4)
        self.d3 = _block(w * 8, w * 2)
        self.d2 = _block(w * 4, w)
        self.d1 = _block(w * 2, w)
        self.head = nn.Conv2d(w, 1, 1)

    def forward(
        self, x0: torch.Tensor, x2: torch.Tensor, time_step: float = 0.5, gap_min: float = 60.0
    ) -> torch.Tensor:
        h, w = x0.shape[-2], x0.shape[-1]
        ph, pw = (8 - h % 8) % 8, (8 - w % 8) % 8
        a = F.pad(x0, [0, pw, 0, ph], mode="replicate")
        b = F.pad(x2, [0, pw, 0, ph], mode="replicate")
        blend = (1.0 - time_step) * a + time_step * b
        t = torch.full_like(a, time_step)
        g = torch.full_like(a, gap_min / 60.0)

        e1 = self.e1(torch.cat([a, b, t, g], dim=1))
        e2 = self.e2(F.max_pool2d(e1, 2))
        e3 = self.e3(F.max_pool2d(e2, 2))
        m = self.mid(F.max_pool2d(e3, 2))
        d3 = self.d3(torch.cat([F.interpolate(m, scale_factor=2.0), e3], dim=1))
        d2 = self.d2(torch.cat([F.interpolate(d3, scale_factor=2.0), e2], dim=1))
        d1 = self.d1(torch.cat([F.interpolate(d2, scale_factor=2.0), e1], dim=1))
        out = torch.clamp(blend + self.residual_scale * torch.tanh(self.head(d1)), 0.0, 1.0)
        return out[..., :h, :w]


def build_model(width: int, residual_scale: float) -> GapUNet:
    return GapUNet(width=width, residual_scale=residual_scale)
