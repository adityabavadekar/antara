"""GOES-19 ABI L1b full-disk band 13.

Anonymous S3, no credentials. Radiance is inverted to brightness temperature with each
granule's own Planck coefficients.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from antara.data import s3
from antara.data.types import GranuleRef

BUCKET = "noaa-goes19"
PRODUCT = "ABI-L1b-RadF"
BAND = "C13"
RAD_FLOOR = 1e-5


def _parse_start(key: str) -> datetime | None:
    """`OR_ABI-L1b-RadF-M6C13_G19_s20261660600225_...` → the `s` field, %Y%j%H%M%S."""
    for token in Path(key).name.split("_"):
        if token.startswith("s") and len(token) >= 14:
            try:
                return datetime.strptime(token[1:14], "%Y%j%H%M%S").replace(tzinfo=UTC)
            except ValueError:
                return None
    return None


def list_granules(start: datetime, end: datetime, workers: int = 8) -> Iterator[GranuleRef]:
    """C13 scans in `[start, end)`.

    The channel goes in the prefix: listings are channel-sorted, so a paged list over the
    hour returns only C01/C02 and C13 looks absent. Keys are day-of-year, so iterating
    ordinal dates keeps a month-boundary window contiguous.

    Only hours the window touches are listed, and they are listed concurrently: each is an
    independent round trip of ~0.3s, so a day is 24 of them.
    """
    prefixes = []
    hour = start.replace(minute=0, second=0, microsecond=0)
    while hour < end:
        prefixes.append(
            f"{PRODUCT}/{hour.year}/{hour.timetuple().tm_yday:03d}/{hour.hour:02d}/"
            f"OR_{PRODUCT}-M6{BAND}_G19_"
        )
        hour += timedelta(hours=1)

    for key, size in s3.list_prefixes(BUCKET, prefixes, workers):
        ts = _parse_start(key)
        if ts is None or not (start <= ts < end):
            continue
        yield GranuleRef(
            sensor="goes19",
            timestamp=ts,
            remote_id=key,
            filename=Path(key).name,
            size_bytes=size,
        )


def fetch(ref: GranuleRef, dst_dir: Path, token: str | None = None, workers: int = 1) -> Path:
    """One object per granule, so `workers` is accepted for a uniform signature."""
    del workers
    return s3.download(BUCKET, ref.remote_id, dst_dir / ref.filename)


def read_bt(path: Path) -> tuple[np.ndarray, dict[str, object]]:
    """Invert Planck on `Rad`, and carry the granule's geolocation.

    The projection and the scan-angle extent travel with the frame because the granule is
    deleted after extraction: without them a stored array is 5424x5424 anonymous pixels, and
    no crop, reprojection or cross-sensor comparison is possible without re-downloading.
    """
    import netCDF4

    with netCDF4.Dataset(str(path)) as ds:
        var = ds.variables["Rad"]
        scale, offset = float(var.scale_factor), float(var.add_offset)
        fill = int(var._FillValue)
        ds.set_auto_maskandscale(False)
        packed = np.asarray(ds.variables["Rad"][:]).copy()
        dqf = np.asarray(ds.variables["DQF"][:]).astype("i1").copy()
        ds.set_auto_maskandscale(True)
        rad = np.where(packed == fill, np.nan, packed * scale + offset).astype("f4")
        fk1 = float(ds.variables["planck_fk1"][:])
        fk2 = float(ds.variables["planck_fk2"][:])
        bc1 = float(ds.variables["planck_bc1"][:])
        bc2 = float(ds.variables["planck_bc2"][:])

        proj = ds.variables["goes_imager_projection"]
        x, y = ds.variables["x"][:], ds.variables["y"][:]
        ext = ds.variables["geospatial_lat_lon_extent"]

        attrs = {
            "band_id": int(ds.variables["band_id"][:]),
            "wavelength_um": float(ds.variables["band_wavelength"][:]),
            "grid_mapping": str(proj.grid_mapping_name),
            "perspective_point_height": float(proj.perspective_point_height),
            "semi_major_axis": float(proj.semi_major_axis),
            "semi_minor_axis": float(proj.semi_minor_axis),
            "longitude_of_projection_origin": float(proj.longitude_of_projection_origin),
            "latitude_of_projection_origin": float(proj.latitude_of_projection_origin),
            "sweep_angle_axis": str(proj.sweep_angle_axis),
            # Scan angles in radians, which with the projection above locate every pixel.
            "x_range_rad": [float(x[0]), float(x[-1])],
            "y_range_rad": [float(y[0]), float(y[-1])],
        }
        geo_bounds = (
            float(ext.geospatial_westbound_longitude),
            float(ext.geospatial_southbound_latitude),
            float(ext.geospatial_eastbound_longitude),
            float(ext.geospatial_northbound_latitude),
        )

    rad = np.where(rad > 0, rad, np.nan)
    bt = (fk2 / np.log(fk1 / np.maximum(rad, RAD_FLOOR) + 1.0) - bc1) / bc2
    attrs["geo_bounds"] = list(geo_bounds)
    # Packed DN and coefficients: radiance and BT stay re-derivable after pruning.
    attrs["raw"] = {"packed": packed, "dqf": dqf}
    attrs["calibration"] = {
        "method": "Planck inversion",
        "planck_fk1": fk1,
        "planck_fk2": fk2,
        "planck_bc1": bc1,
        "planck_bc2": bc2,
        "scale_factor": scale,
        "add_offset": offset,
        "fill_value": int(fill),
        "rad_floor": RAD_FLOOR,
        "formula": "rad = packed*scale + offset; bt = (fk2/ln(fk1/rad + 1) - bc1)/bc2",
        "reversible": True,
    }
    return bt.astype("f4"), attrs
