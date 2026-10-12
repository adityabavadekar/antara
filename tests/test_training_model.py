import pytest
import torch

from antara.training.model import ARCHITECTURES, FlowGapNet, build_model


@pytest.mark.parametrize("arch", sorted(ARCHITECTURES))
def test_scripted_shape_and_range(arch: str) -> None:
    model = torch.jit.script(build_model(arch, 8, 0.25, {"base_channels": 8}).eval())
    x0, x2 = torch.rand(2, 1, 50, 61), torch.rand(2, 1, 50, 61)
    with torch.no_grad():
        out = model(x0, x2, 0.5, 40.0)
    assert out.shape == x0.shape
    assert float(out.min()) >= 0.0 and float(out.max()) <= 1.0


def test_flow_warp_zero_flow_is_identity() -> None:
    model = FlowGapNet(base_channels=8, refine_width=8)
    x = torch.rand(1, 1, 32, 32)
    assert torch.allclose(model._warp(x, torch.zeros(1, 2, 32, 32)), x, atol=1e-5)


def test_flow_warp_shifts_by_flow() -> None:
    model = FlowGapNet(base_channels=8, refine_width=8)
    x = torch.zeros(1, 1, 16, 16)
    x[..., 8] = 1.0
    flow = torch.zeros(1, 2, 16, 16)
    flow[:, 0] = 2.0  # sample two pixels to the right
    assert torch.allclose(model._warp(x, flow)[..., 6], torch.ones(1, 1, 16), atol=1e-5)


def test_unknown_arch() -> None:
    with pytest.raises(ValueError, match="unknown arch"):
        build_model("a2_field", 8, 0.25, {})
