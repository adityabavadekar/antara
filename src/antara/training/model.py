"""Interpolators: GapUNet (residual over the linear blend) and FlowGapNet (flow warp + residual)."""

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
    """`forward(x0, x2, time_step)` on normalized BT; `gap_min` defaults to INSAT's 60 for the API."""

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


def _conv(cin: int, cout: int, stride: int = 1) -> nn.Sequential:
    return nn.Sequential(nn.Conv2d(cin, cout, 3, stride, 1), nn.PReLU(cout))


class _FlowBlock(nn.Module):
    """One pyramid level: refines both flows (pixels) and the occlusion logit at 1/scale."""

    def __init__(self, cin: int, c: int) -> None:
        super().__init__()
        self.down = nn.Sequential(_conv(cin, c // 2, 2), _conv(c // 2, c, 2))
        self.body = nn.Sequential(*[_conv(c, c) for _ in range(6)])
        self.up = nn.ConvTranspose2d(c, 5, 4, 2, 1)
        # Zero flow and an even mask at the start, so training begins from the linear blend.
        nn.init.zeros_(self.up.weight)
        if self.up.bias is not None:
            nn.init.zeros_(self.up.bias)

    def forward(
        self, x: torch.Tensor, flow: torch.Tensor, scale: float
    ) -> tuple[torch.Tensor, torch.Tensor]:
        if scale != 1.0:
            x = F.interpolate(x, scale_factor=1.0 / scale, mode="bilinear", align_corners=False)
            flow = (
                F.interpolate(flow, scale_factor=1.0 / scale, mode="bilinear", align_corners=False)
                / scale
            )
        y = self.down(torch.cat([x, flow], 1))
        y = self.up(self.body(y) + y)
        y = F.interpolate(y, scale_factor=scale * 2.0, mode="bilinear", align_corners=False)
        return y[:, :4] * scale * 2.0, y[:, 4:5]


class FlowGapNet(nn.Module):
    """Coarse-to-fine bidirectional flow (RIFE-style), occlusion-weighted warp, residual refine."""

    def __init__(
        self,
        base_channels: int = 32,
        pyramid_levels: int = 3,
        explicit_occlusion: bool = True,
        refine_width: int = 32,
        residual_scale: float = 0.25,
    ) -> None:
        super().__init__()
        self.levels = pyramid_levels
        self.pad_multiple = 1 << (pyramid_levels + 1)
        self.explicit_occlusion = explicit_occlusion
        self.residual_scale = residual_scale
        self.blocks = nn.ModuleList(
            [
                _FlowBlock(11, base_channels * 2 ** (pyramid_levels - 1 - i))
                for i in range(pyramid_levels)
            ]
        )
        w = refine_width
        self.r1 = _block(7, w)
        self.r2 = _block(w, w * 2)
        self.r3 = _block(w * 2, w * 4)
        self.rd2 = _block(w * 6, w * 2)
        self.rd1 = _block(w * 3, w)
        self.head = nn.Conv2d(w, 1, 1)

    def _warp(self, x: torch.Tensor, flow: torch.Tensor) -> torch.Tensor:
        # In float32: half-precision sampling coordinates are too coarse for sub-pixel motion.
        x = x.float()
        h, w = x.shape[-2], x.shape[-1]
        ys = torch.linspace(-1.0, 1.0, h, device=x.device, dtype=x.dtype)
        xs = torch.linspace(-1.0, 1.0, w, device=x.device, dtype=x.dtype)
        gy, gx = torch.meshgrid(ys, xs, indexing="ij")
        flow = flow.float()
        grid = torch.stack(
            [
                gx.unsqueeze(0) + flow[:, 0] * (2.0 / (w - 1)),
                gy.unsqueeze(0) + flow[:, 1] * (2.0 / (h - 1)),
            ],
            dim=-1,
        )
        return F.grid_sample(x, grid, mode="bilinear", padding_mode="border", align_corners=True)

    def forward(
        self, x0: torch.Tensor, x2: torch.Tensor, time_step: float = 0.5, gap_min: float = 60.0
    ) -> torch.Tensor:
        h, w = x0.shape[-2], x0.shape[-1]
        m = self.pad_multiple
        ph, pw = (m - h % m) % m, (m - w % m) % m
        a = F.pad(x0, [0, pw, 0, ph], mode="replicate")
        b = F.pad(x2, [0, pw, 0, ph], mode="replicate")
        n, _, hp, wp = a.shape
        t = torch.full_like(a, time_step)
        g = torch.full_like(a, gap_min / 60.0)
        flow = torch.zeros(n, 4, hp, wp, device=a.device, dtype=a.dtype)
        mask = torch.zeros_like(a)
        w0, w2 = a, b
        for i, block in enumerate(self.blocks):
            scale = float(1 << (self.levels - 1 - i))
            df, dm = block(torch.cat([a, b, w0, w2, t, g, mask], 1), flow, scale)
            flow = flow + df
            mask = mask + dm
            w0 = self._warp(a, flow[:, :2])
            w2 = self._warp(b, flow[:, 2:4])
        if self.explicit_occlusion:
            occ = torch.sigmoid(mask)
        else:
            occ = torch.full_like(a, 1.0 - time_step)
        merged = occ * w0 + (1.0 - occ) * w2

        e1 = self.r1(torch.cat([a, b, w0, w2, merged, t, g], 1))
        e2 = self.r2(F.max_pool2d(e1, 2))
        e3 = self.r3(F.max_pool2d(e2, 2))
        d2 = self.rd2(torch.cat([F.interpolate(e3, scale_factor=2.0), e2], 1))
        d1 = self.rd1(torch.cat([F.interpolate(d2, scale_factor=2.0), e1], 1))
        out = torch.clamp(merged + self.residual_scale * torch.tanh(self.head(d1)), 0.0, 1.0)
        return out[..., :h, :w]


# RIFE v4.26 IFNet (Practical-RIFE, MIT licence, hzwer): the inference path, made scriptable and
# single-channel. Layer names match the published checkpoint so its weights load directly.


def _lrelu_conv(cin: int, cout: int, stride: int) -> nn.Sequential:
    return nn.Sequential(nn.Conv2d(cin, cout, 3, stride, 1), nn.LeakyReLU(0.2, True))


class _RifeHead(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.cnn0 = nn.Conv2d(3, 16, 3, 2, 1)
        self.cnn1 = nn.Conv2d(16, 16, 3, 1, 1)
        self.cnn2 = nn.Conv2d(16, 16, 3, 1, 1)
        self.cnn3 = nn.ConvTranspose2d(16, 4, 4, 2, 1)
        self.relu = nn.LeakyReLU(0.2, True)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = self.relu(self.cnn0(x))
        x = self.relu(self.cnn1(x))
        x = self.relu(self.cnn2(x))
        return self.cnn3(x)


class _RifeResConv(nn.Module):
    def __init__(self, c: int) -> None:
        super().__init__()
        self.conv = nn.Conv2d(c, c, 3, 1, 1)
        self.beta = nn.Parameter(torch.ones((1, c, 1, 1)))
        self.relu = nn.LeakyReLU(0.2, True)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.relu(self.conv(x) * self.beta + x)


class _RifeBlock(nn.Module):
    def __init__(self, in_planes: int, c: int) -> None:
        super().__init__()
        self.conv0 = nn.Sequential(_lrelu_conv(in_planes, c // 2, 2), _lrelu_conv(c // 2, c, 2))
        self.convblock = nn.Sequential(*[_RifeResConv(c) for _ in range(8)])
        self.lastconv = nn.Sequential(nn.ConvTranspose2d(c, 4 * 13, 4, 2, 1), nn.PixelShuffle(2))

    def forward(
        self, x: torch.Tensor, flow: torch.Tensor | None, scale: float
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        x = F.interpolate(x, scale_factor=1.0 / scale, mode="bilinear", align_corners=False)
        if flow is not None:
            flow = (
                F.interpolate(flow, scale_factor=1.0 / scale, mode="bilinear", align_corners=False)
                / scale
            )
            x = torch.cat((x, flow), 1)
        feat = self.convblock(self.conv0(x))
        tmp = F.interpolate(
            self.lastconv(feat), scale_factor=scale, mode="bilinear", align_corners=False
        )
        return tmp[:, :4] * scale, tmp[:, 4:5], tmp[:, 5:]


def _backwarp(x: torch.Tensor, flow: torch.Tensor) -> torch.Tensor:
    x = x.float()
    flow = flow.float()
    h, w = x.shape[-2], x.shape[-1]
    ys = torch.linspace(-1.0, 1.0, h, device=x.device, dtype=x.dtype)
    xs = torch.linspace(-1.0, 1.0, w, device=x.device, dtype=x.dtype)
    gy, gx = torch.meshgrid(ys, xs, indexing="ij")
    grid = torch.stack(
        [
            gx.unsqueeze(0) + flow[:, 0] * (2.0 / (w - 1)),
            gy.unsqueeze(0) + flow[:, 1] * (2.0 / (h - 1)),
        ],
        dim=-1,
    )
    return F.grid_sample(x, grid, mode="bilinear", padding_mode="border", align_corners=True)


class RIFENet(nn.Module):
    """RIFE on one-channel BT: the channel is repeated to the three the network was trained on."""

    def __init__(self) -> None:
        super().__init__()
        self.blocks = nn.ModuleList(
            [
                _RifeBlock(7 + 8, 192),
                _RifeBlock(8 + 4 + 8 + 8, 128),
                _RifeBlock(8 + 4 + 8 + 8, 96),
                _RifeBlock(8 + 4 + 8 + 8, 64),
                _RifeBlock(8 + 4 + 8 + 8, 32),
            ]
        )
        self.encode = _RifeHead()
        self.scales = [16.0, 8.0, 4.0, 2.0, 1.0]

    def load_pretrained(self, path: str) -> None:
        state = torch.load(path, map_location="cpu")
        state = {k.replace("module.", ""): v for k, v in state.items()}
        renamed = {}
        for k, v in state.items():
            for i in range(5):
                if k.startswith(f"block{i}."):
                    k = f"blocks.{i}." + k[len(f"block{i}.") :]
            renamed[k] = v
        missing, _ = self.load_state_dict(renamed, strict=False)
        if missing:
            raise RuntimeError(f"RIFE weights lack {missing[:5]}")

    def forward(
        self, x0: torch.Tensor, x2: torch.Tensor, time_step: float = 0.5, gap_min: float = 60.0
    ) -> torch.Tensor:
        h, w = x0.shape[-2], x0.shape[-1]
        ph, pw = (32 - h % 32) % 32, (32 - w % 32) % 32
        img0 = F.pad(x0, [0, pw, 0, ph], mode="replicate").repeat(1, 3, 1, 1)
        img1 = F.pad(x2, [0, pw, 0, ph], mode="replicate").repeat(1, 3, 1, 1)
        t = torch.full_like(img0[:, :1], time_step)
        f0 = self.encode(img0)
        f1 = self.encode(img1)
        flow = torch.zeros_like(img0[:, :2]).repeat(1, 2, 1, 1)
        mask = torch.zeros_like(t)
        feat = torch.zeros_like(img0[:, :1]).repeat(1, 8, 1, 1)
        w0, w1 = img0, img1
        for i, block in enumerate(self.blocks):
            if i == 0:
                flow, mask, feat = block(
                    torch.cat((img0, img1, f0, f1, t), 1), None, self.scales[i]
                )
            else:
                wf0 = _backwarp(f0, flow[:, :2]).to(f0.dtype)
                wf1 = _backwarp(f1, flow[:, 2:4]).to(f1.dtype)
                fd, mask, feat = block(
                    torch.cat((w0, w1, wf0, wf1, t, mask, feat), 1), flow, self.scales[i]
                )
                flow = flow + fd
            w0 = _backwarp(img0, flow[:, :2]).to(img0.dtype)
            w1 = _backwarp(img1, flow[:, 2:4]).to(img1.dtype)
        m = torch.sigmoid(mask)
        out = (w0 * m + w1 * (1 - m)).mean(dim=1, keepdim=True)
        return torch.clamp(out, 0.0, 1.0)[..., :h, :w]


ARCHITECTURES = {"gap_unet": "GapUNet", "a1_pyramid": "FlowGapNet", "rife": "RIFE v4.26"}


def build_model(arch: str, width: int, residual_scale: float, opts: dict) -> nn.Module:
    if arch == "gap_unet":
        return GapUNet(width=width, residual_scale=residual_scale)
    if arch == "a1_pyramid":
        return FlowGapNet(
            base_channels=int(opts.get("base_channels", 32)),
            pyramid_levels=int(opts.get("pyramid_levels", 3)),
            explicit_occlusion=bool(opts.get("explicit_occlusion", True)),
            refine_width=width,
            residual_scale=residual_scale,
        )
    if arch == "rife":
        model = RIFENet()
        if opts.get("weights"):
            model.load_pretrained(str(opts["weights"]))
        return model
    raise ValueError(f"unknown arch {arch!r}; expected one of {sorted(ARCHITECTURES)}")
