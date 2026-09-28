"""PNG rendering of brightness-temperature fields, numpy + Pillow only.

Two fixed colormaps, each a 256-entry RGB lookup table interpolated from a few control points:

- `thermal` follows the meteorological IR convention: warm surfaces dark, cold cloud tops
  bright. Going from warm to cold: near-black (330 K) -> dark red -> red -> orange -> yellow
  -> white (~210 K, deep convective tops) -> cyan -> blue at the very cold end (180 K), so
  overshooting tops stand out against the white anvils instead of saturating.
- `error` is for absolute errors (0..15 K by convention): black -> purple -> magenta ->
  orange -> pale yellow, an inferno-like ramp where zero error disappears into the background.
- `error_r` is `error` reversed, for per-pixel SSIM (0..1): low similarity is bright.

NaN (off-disk space, missing truth) renders fully transparent.
"""

from __future__ import annotations

import base64
from io import BytesIO
from typing import Any, Literal

import numpy as np
from PIL import Image

THERMAL_VMIN_K = 180.0
THERMAL_VMAX_K = 330.0
ERROR_VMIN_K = 0.0
ERROR_VMAX_K = 15.0

SSIM_VMIN = 0.0
SSIM_VMAX = 1.0

# `error_r` is `error` reversed, for scores where low is bad (SSIM): low renders bright.
Cmap = Literal["thermal", "error", "error_r"]

# (position in 0..1 of the LUT, RGB). For `thermal`, position 0 is the COLD end (vmin).
_THERMAL_POINTS: tuple[tuple[float, tuple[int, int, int]], ...] = (
    (0.00, (30, 50, 190)),  # 180 K  blue: coldest overshooting tops
    (0.10, (70, 200, 255)),  # 195 K  cyan
    (0.20, (255, 255, 255)),  # 210 K  white: deep convective anvils
    (0.35, (255, 225, 110)),  # 232 K  yellow
    (0.50, (250, 145, 35)),  # 255 K  orange: mid-level cloud
    (0.65, (190, 55, 20)),  # 278 K  red
    (0.80, (95, 20, 15)),  # 300 K  dark red: warm surface
    (1.00, (8, 4, 4)),  # 330 K  near black: hottest land
)

_ERROR_POINTS: tuple[tuple[float, tuple[int, int, int]], ...] = (
    (0.00, (0, 0, 4)),
    (0.25, (80, 18, 123)),
    (0.50, (182, 54, 121)),
    (0.75, (251, 136, 97)),
    (1.00, (252, 253, 191)),
)


def build_lut(points: tuple[tuple[float, tuple[int, int, int]], ...]) -> np.ndarray:
    """256x3 uint8 table linearly interpolated between control points."""
    xs = np.array([p for p, _ in points], dtype=np.float64)
    rgb = np.array([c for _, c in points], dtype=np.float64)
    grid = np.linspace(0.0, 1.0, 256)
    lut = np.stack([np.interp(grid, xs, rgb[:, k]) for k in range(3)], axis=1)
    return np.round(lut).astype(np.uint8)


LUTS: dict[str, np.ndarray] = {
    "thermal": build_lut(_THERMAL_POINTS),
    "error": build_lut(_ERROR_POINTS),
}
LUTS["error_r"] = LUTS["error"][::-1].copy()


def _indices(a: np.ndarray, vmin: float, vmax: float) -> np.ndarray:
    """uint8 palette indices: 0 for NaN, 1..255 over [vmin, vmax] (clipped)."""
    finite = np.isfinite(a)
    span = float(vmax - vmin) or 1.0
    norm = np.clip((np.where(finite, a, vmin) - vmin) / span, 0.0, 1.0)
    idx = (1 + np.round(norm * 254.0)).astype(np.uint8)
    idx[~finite] = 0
    return idx


def _palette(cmap: Cmap) -> list[int]:
    """Flat 256x3 palette matching `_indices`: slot 0 is the transparent NaN colour."""
    lut = LUTS[cmap]
    pal = np.zeros((256, 3), dtype=np.uint8)
    pal[1:] = lut[np.round(np.linspace(0, 255, 255)).astype(int)]
    return pal.ravel().tolist()


def colorize(arr: np.ndarray, vmin: float, vmax: float, cmap: Cmap = "thermal") -> np.ndarray:
    """HxWx4 uint8 RGBA. NaN/inf -> alpha 0. Values are clipped to [vmin, vmax]."""
    if cmap not in LUTS:
        raise ValueError(f"unknown colormap {cmap!r}")
    a = _as_2d(arr)
    idx = _indices(a, vmin, vmax)
    pal = np.asarray(_palette(cmap), dtype=np.uint8).reshape(256, 3)
    rgba = np.empty((*a.shape, 4), dtype=np.uint8)
    rgba[..., :3] = pal[idx]
    rgba[..., 3] = np.where(idx == 0, 0, 255).astype(np.uint8)
    return rgba


def _as_2d(arr: np.ndarray) -> np.ndarray:
    a = np.asarray(arr, dtype=np.float32)
    if a.ndim != 2:
        raise ValueError(f"expected a 2D array, got shape {a.shape}")
    return a


def downscale(arr: np.ndarray, max_side: int) -> np.ndarray:
    """Area-average down to `max_side` on the long edge; a pixel stays NaN if mostly NaN."""
    a = _as_2d(arr)
    h, w = a.shape
    if max(h, w) <= max_side:
        return a
    scale = max_side / max(h, w)
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    finite = np.isfinite(a)
    filled = Image.fromarray(np.where(finite, a, 0.0).astype(np.float32), mode="F")
    weight = Image.fromarray(finite.astype(np.float32), mode="F")
    s = np.asarray(filled.resize(size, Image.Resampling.BOX), dtype=np.float32)
    m = np.asarray(weight.resize(size, Image.Resampling.BOX), dtype=np.float32)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = s / m
    out[m < 0.5] = np.nan
    return out


def palette_image(
    arr: np.ndarray,
    vmin: float = THERMAL_VMIN_K,
    vmax: float = THERMAL_VMAX_K,
    cmap: Cmap = "thermal",
    max_side: int | None = None,
) -> Image.Image:
    """8-bit palette image of the field; slot 0 is NaN (black in the palette, transparent in PNGs)."""
    if cmap not in LUTS:
        raise ValueError(f"unknown colormap {cmap!r}")
    a = _as_2d(arr)
    if max_side is not None:
        a = downscale(a, max_side)
    img = Image.fromarray(_indices(a, vmin, vmax), mode="P")
    img.putpalette(_palette(cmap))
    return img


def nearest_palette_index(cmap: Cmap, rgb: tuple[int, int, int]) -> int:
    """Palette slot (1..255) whose colour is closest to `rgb`, for drawing on palette images."""
    pal = np.asarray(_palette(cmap), dtype=np.int32).reshape(256, 3)[1:]
    return 1 + int(np.argmin(((pal - np.asarray(rgb)) ** 2).sum(axis=1)))


def render_png(
    arr: np.ndarray,
    vmin: float = THERMAL_VMIN_K,
    vmax: float = THERMAL_VMAX_K,
    cmap: Cmap = "thermal",
    max_side: int | None = None,
) -> dict[str, Any]:
    """The contract's IMG object: base64 PNG plus its pixel size and colour range.

    Written as an 8-bit palette PNG with a transparent slot 0 for NaN: a quarter of the pixel
    data of RGBA, so it encodes ~4x faster and ships smaller, with no visible loss (the LUT
    has 256 entries anyway).
    """
    img = palette_image(arr, vmin, vmax, cmap, max_side)
    buf = BytesIO()
    img.save(buf, format="PNG", transparency=0, compress_level=3)
    return {
        "png_b64": base64.b64encode(buf.getvalue()).decode("ascii"),
        "width": img.width,
        "height": img.height,
        "vmin_k": vmin,
        "vmax_k": vmax,
    }


def render_thermal(arr: np.ndarray, max_side: int | None = None) -> dict[str, Any]:
    return render_png(arr, THERMAL_VMIN_K, THERMAL_VMAX_K, "thermal", max_side)


def render_error(arr: np.ndarray, max_side: int | None = None) -> dict[str, Any]:
    return render_png(arr, ERROR_VMIN_K, ERROR_VMAX_K, "error", max_side)


def render_ssim(arr: np.ndarray, max_side: int | None = None) -> dict[str, Any]:
    """Per-pixel SSIM over 0..1 with the reversed error ramp, so poorly matched areas glow."""
    return render_png(arr, SSIM_VMIN, SSIM_VMAX, "error_r", max_side)


def quantize_bt(arr: np.ndarray, max_side: int | None = None) -> dict[str, Any]:
    """BT as 8-bit codes for client-side colormaps and pixel probes.

    Code 0 is NaN; 1..255 span THERMAL_VMIN_K..THERMAL_VMAX_K, about 0.59 K per step, which is
    finer than a display needs and a quarter of float32's size.
    """
    a = _as_2d(np.asarray(arr, dtype=np.float32))
    if max_side is not None:
        a = downscale(a, max_side)
    span = THERMAL_VMAX_K - THERMAL_VMIN_K
    codes = np.zeros(a.shape, dtype=np.uint8)
    finite = np.isfinite(a)
    codes[finite] = 1 + np.round(
        np.clip((a[finite] - THERMAL_VMIN_K) / span, 0.0, 1.0) * 254
    ).astype(np.uint8)
    return {
        "u8_b64": base64.b64encode(codes.tobytes()).decode("ascii"),
        "width": int(a.shape[1]),
        "height": int(a.shape[0]),
        "vmin_k": THERMAL_VMIN_K,
        "vmax_k": THERMAL_VMAX_K,
        "nan_code": 0,
    }
