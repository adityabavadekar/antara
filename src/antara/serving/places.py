"""Countries in a crop: names, borders in crop pixels and a coarse lookup grid for hover.

Boundaries are Natural Earth's India point-of-view edition, so the map matches India's official
boundaries. Positions come from nominal navigation (see geo.py): good to a few km.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from antara.serving import geo

DATA = Path(__file__).parent / "data" / "countries_ind.geojson"
GRID = 64
# Border vertices further apart than this (crop pixels) start a new line: the path left the disk.
MAX_JUMP_PX = 40.0


@lru_cache(maxsize=1)
def _countries() -> list[tuple[str, str | None, Any]]:
    from shapely.geometry import shape
    from shapely.prepared import prep

    fc = json.loads(DATA.read_text())
    out = []
    for f in fc["features"]:
        g = shape(f["geometry"])
        out.append((f["properties"]["name"], f["properties"].get("iso2"), (g, prep(g))))
    return out


def _bbox(
    proj: dict[str, float], row0: int, col0: int, size: int
) -> tuple[float, float, float, float] | None:
    edge = np.linspace(0, size - 1, 24)
    rows = np.concatenate([np.full_like(edge, 0), np.full_like(edge, size - 1), edge, edge]) + row0
    cols = np.concatenate([edge, edge, np.full_like(edge, 0), np.full_like(edge, size - 1)]) + col0
    lat, lon = geo.latlon_grid(proj, rows, cols)
    ok = np.isfinite(lat)
    if not ok.any():
        return None
    return float(lon[ok].min()), float(lat[ok].min()), float(lon[ok].max()), float(lat[ok].max())


def _borders(
    proj: dict[str, float], geom: Any, row0: int, col0: int, size: int
) -> list[list[list[float]]]:
    lines = []
    polys = getattr(geom, "geoms", [geom])
    for poly in polys:
        for ring in [poly.exterior, *poly.interiors]:
            lon, lat = np.asarray(ring.coords).T
            r, c = geo.pixel_grid(proj, lat, lon)
            x, y = c - col0, r - row0
            inside = (
                np.isfinite(x)
                & (x > -size * 0.1)
                & (x < size * 1.1)
                & (y > -size * 0.1)
                & (y < size * 1.1)
            )
            current: list[list[float]] = []
            for i in range(len(x)):
                if not inside[i] or (
                    current
                    and abs(x[i] - current[-1][0]) + abs(y[i] - current[-1][1]) > MAX_JUMP_PX
                ):
                    if len(current) > 1:
                        lines.append(current)
                    current = []
                if inside[i]:
                    current.append([round(float(x[i]), 1), round(float(y[i]), 1)])
            if len(current) > 1:
                lines.append(current)
    return lines


def crop_places(
    geos: dict[str, Any] | None, frame_shape: tuple[int, int], row0: int, col0: int, size: int
) -> dict[str, Any] | None:
    """Countries covering the crop (largest share first), their borders, and a GRID x GRID index."""
    if not geos:
        return None
    from shapely.geometry import Point, box

    proj = geo.projection(geos, frame_shape)
    bb = _bbox(proj, row0, col0, size)
    if bb is None:
        return None
    window = box(*bb)
    near = [(n, iso, g) for n, iso, g in _countries() if g[0].intersects(window)]

    centres = (np.arange(GRID) + 0.5) * size / GRID
    rows, cols = np.meshgrid(centres + row0, centres + col0, indexing="ij")
    lat, lon = geo.latlon_grid(proj, rows, cols)
    grid = np.full((GRID, GRID), -1, dtype=np.int16)
    for k, (_, _, (_, prepared)) in enumerate(near):
        for i, j in zip(*np.nonzero(np.isfinite(lat) & (grid < 0)), strict=True):
            if prepared.contains(Point(float(lon[i, j]), float(lat[i, j]))):
                grid[i, j] = k
    counts = np.bincount(grid[grid >= 0].ravel(), minlength=len(near))
    on_disk = int(np.isfinite(lat).sum()) or 1
    order = [k for k in np.argsort(-counts) if counts[k] > 0]
    remap = {int(k): n for n, k in enumerate(order)}
    grid = np.vectorize(lambda v: remap.get(int(v), -1))(grid).astype(int)
    return {
        "countries": [
            {"name": near[k][0], "iso2": near[k][1], "share": round(float(counts[k]) / on_disk, 4)}
            for k in order
        ],
        "grid": grid.tolist(),
        "grid_size": GRID,
        "borders": [
            line for k in order for line in _borders(proj, near[k][2][0], row0, col0, size)
        ],
        "water_share": round(1.0 - float(counts.sum()) / on_disk, 4),
        "source": "Natural Earth 1:10m, India point of view",
    }
