"""Pixel to latitude/longitude on a sensor's nominal geostationary grid (CGMS LRIT/HRIT)."""

from __future__ import annotations

import math
from typing import Any

H_M = 42_164_160.0
R_EQ_M = 6_378_137.0
R_POL_M = 6_356_752.31414


def projection(geos: dict[str, Any], frame_shape: tuple[int, int]) -> dict[str, float]:
    """Scan-angle grid of a served frame; a frame pooled from the native grid has a coarser step."""
    rows, cols = frame_shape
    step = float(geos["step_urad"]) * 1e-6 * float(geos["native_px"]) / max(rows, cols)
    return {
        "sub_lon_deg": float(geos["sub_lon_deg"]),
        "step_rad": step,
        # Scan angles of pixel (0, 0)'s centre; x grows east, y grows north.
        "x0_rad": -step * (cols - 1) / 2,
        "y0_rad": step * (rows - 1) / 2,
        "h_m": H_M,
        "r_eq_m": R_EQ_M,
        "r_pol_m": R_POL_M,
    }


def latlon(p: dict[str, float], row: float, col: float) -> tuple[float, float] | None:
    """Latitude and longitude in degrees, or None off the Earth's disk."""
    x = p["x0_rad"] + col * p["step_rad"]
    y = p["y0_rad"] - row * p["step_rad"]
    req2, rpol2 = R_EQ_M**2, R_POL_M**2
    a = math.sin(x) ** 2 + math.cos(x) ** 2 * (math.cos(y) ** 2 + req2 / rpol2 * math.sin(y) ** 2)
    b = -2 * H_M * math.cos(x) * math.cos(y)
    c = H_M**2 - req2
    disc = b * b - 4 * a * c
    if disc < 0:
        return None
    rs = (-b - math.sqrt(disc)) / (2 * a)
    sx = rs * math.cos(x) * math.cos(y)
    sy = -rs * math.sin(x)
    sz = rs * math.cos(x) * math.sin(y)
    lat = math.degrees(math.atan(req2 / rpol2 * sz / math.hypot(H_M - sx, sy)))
    lon = p["sub_lon_deg"] - math.degrees(math.atan(sy / (H_M - sx)))
    return round(lat, 4), round((lon + 180) % 360 - 180, 4)


def crop_geo(
    geos: dict[str, Any] | None, frame_shape: tuple[int, int], row: int, col: int, size: int
) -> dict[str, Any] | None:
    """Projection for per-pixel lookup in the browser, plus the crop's centre and corners."""
    if not geos:
        return None
    p = projection(geos, frame_shape)
    last = size - 1
    corners = {
        "nw": latlon(p, row, col),
        "ne": latlon(p, row, col + last),
        "sw": latlon(p, row + last, col),
        "se": latlon(p, row + last, col + last),
    }
    return {
        "projection": p,
        "crop_origin": [row, col],
        "centre": latlon(p, row + last / 2, col + last / 2),
        "corners": corners,
        "nominal": True,
    }


def pixel(p: dict[str, float], lat: float, lon: float) -> tuple[int, int] | None:
    """Row and column of a latitude/longitude, or None when it is not visible from the satellite."""
    req2, rpol2 = R_EQ_M**2, R_POL_M**2
    phi = math.radians(lat)
    lat_c = math.atan(rpol2 / req2 * math.tan(phi))
    e2 = (req2 - rpol2) / req2
    rc = R_POL_M / math.sqrt(1 - e2 * math.cos(lat_c) ** 2)
    dlon = math.radians(lon - p["sub_lon_deg"])
    sx = H_M - rc * math.cos(lat_c) * math.cos(dlon)
    sy = -rc * math.cos(lat_c) * math.sin(dlon)
    sz = rc * math.sin(lat_c)
    if H_M * (H_M - sx) < sy * sy + req2 / rpol2 * sz * sz:
        return None
    x = math.asin(-sy / math.sqrt(sx * sx + sy * sy + sz * sz))
    y = math.atan(sz / sx)
    return round((p["y0_rad"] - y) / p["step_rad"]), round((x - p["x0_rad"]) / p["step_rad"])


def default_center(sensor: str | None, frame_shape: tuple[int, int]) -> tuple[int, int] | None:
    """Pixel of the sensor's `display.default_region`, when the frame is a full disk."""
    from antara.config import get_params

    params = get_params()
    geos = (params.get("data", {}).get("geos") or {}).get(sensor or "")
    region = (params.get("display", {}).get("default_region") or {}).get(sensor or "")
    if not geos or not region:
        return None
    if not any(max(frame_shape) * k == int(geos["native_px"]) for k in (1, 2, 4)):
        return None
    return pixel(projection(geos, frame_shape), float(region["lat"]), float(region["lon"]))


def latlon_grid(p: dict[str, float], rows: Any, cols: Any) -> tuple[Any, Any]:
    """Vectorised `latlon`: arrays of latitude and longitude, NaN off the disk."""
    import numpy as np

    x = p["x0_rad"] + np.asarray(cols, dtype=np.float64) * p["step_rad"]
    y = p["y0_rad"] - np.asarray(rows, dtype=np.float64) * p["step_rad"]
    req2, rpol2 = R_EQ_M**2, R_POL_M**2
    a = np.sin(x) ** 2 + np.cos(x) ** 2 * (np.cos(y) ** 2 + req2 / rpol2 * np.sin(y) ** 2)
    b = -2 * H_M * np.cos(x) * np.cos(y)
    c = H_M**2 - req2
    disc = b * b - 4 * a * c
    with np.errstate(invalid="ignore"):
        rs = (-b - np.sqrt(disc)) / (2 * a)
    sx, sy, sz = rs * np.cos(x) * np.cos(y), -rs * np.sin(x), rs * np.cos(x) * np.sin(y)
    lat = np.degrees(np.arctan(req2 / rpol2 * sz / np.hypot(H_M - sx, sy)))
    lon = p["sub_lon_deg"] - np.degrees(np.arctan(sy / (H_M - sx)))
    lon = (lon + 180) % 360 - 180
    off = disc < 0
    return np.where(off, np.nan, lat), np.where(off, np.nan, lon)


def pixel_grid(p: dict[str, float], lat: Any, lon: Any) -> tuple[Any, Any]:
    """Vectorised `pixel` as fractional rows and columns; NaN where the point is not visible."""
    import numpy as np

    req2, rpol2 = R_EQ_M**2, R_POL_M**2
    phi = np.radians(np.asarray(lat, dtype=np.float64))
    lat_c = np.arctan(rpol2 / req2 * np.tan(phi))
    e2 = (req2 - rpol2) / req2
    rc = R_POL_M / np.sqrt(1 - e2 * np.cos(lat_c) ** 2)
    dlon = np.radians(np.asarray(lon, dtype=np.float64) - p["sub_lon_deg"])
    sx = H_M - rc * np.cos(lat_c) * np.cos(dlon)
    sy = -rc * np.cos(lat_c) * np.sin(dlon)
    sz = rc * np.sin(lat_c)
    hidden = H_M * (H_M - sx) < sy * sy + req2 / rpol2 * sz * sz
    x = np.arcsin(-sy / np.sqrt(sx * sx + sy * sy + sz * sz))
    y = np.arctan(sz / sx)
    row = (p["y0_rad"] - y) / p["step_rad"]
    col = (x - p["x0_rad"]) / p["step_rad"]
    return np.where(hidden, np.nan, row), np.where(hidden, np.nan, col)
